/*-------------------------------------------------------------------------
  support.c - startup for PIC14 (enhanced core) regression tests with a
  RAM mailbox

  Same protocol as ports/pic16-mbox/support.c: output goes into a RAM
  buffer that tools/run-sim.py reads after the program reaches _exit.

    mailbox           char buffer, kept NUL-terminated after every character
    mailbox_ovf       set to 1 when a character did not fit
    mailbox_tail      ring of the characters written after an overflow
    mailbox_tail_pos  next write position in the ring
    _exit             code label reached when the test is done (spins there)

  "Running <test>" lines are dropped, as in the pic16 port.

  A bank holds only 80 bytes of GPR, and the pic14 port cannot yet place a
  larger object.  So the buffer is MAILBOX_BANKS whole GPR blocks, reserved
  with absolute arrays and written through FSR1 in linear data memory:
  linear address 0x2000 + 80*b + i is GPR byte i (0..79) of bank b, and
  incrementing past one bank's block continues in the next bank's
  (DS40001795K section 4.5.2, PDF p.62).  The runner reads the blocks in
  the same linear order.

  Defaults are for the 16F18345: GPR blocks of banks 7-10 at 0x3A0, 0x420,
  0x4A0, 0x520 (GPRDataSector gpr7..gpr10 in PIC16F18345.PIC,
  PIC16F1xxxx_DFP).  Nothing in the compiler or libraries uses FSR1.

  This program is free software; you can redistribute it and/or modify it
  under the terms of the GNU General Public License as published by the
  Free Software Foundation; either version 2, or (at your option) any
  later version.
-------------------------------------------------------------------------*/

#include <pic16regs.h>
#include <stdint.h>

/* WDT off for the whole run: the tests take millions of cycles.
   _WDTE_OFF is a CONFIG2 option in the 16F18345 header. */
static const __code uint16_t __at (_CONFIG2) configword2 = _WDTE_OFF;

/* All data of this file is linked at fixed addresses, in the GPR blocks of
   banks 7-11 (GPRDataSector gpr7-gpr11 in PIC16F18345.PIC,
   PIC16F1xxxx_DFP 1.32.471), none in relocatable RAM: the stock pic14
   port's support.c has no data, and some tests take fixed addresses without
   reserving them, so the tests' own data must be laid out as it is there.
   The mailbox takes banks 7-10, the tail ring and the variables bank 11. */
#ifndef MAILBOX_BANK
#define MAILBOX_BANK  7        /* first bank of the buffer */
#endif
#define MAILBOX_BANKS 4        /* four 80-byte blocks: banks 7-10 */
#define MAILBOX_SIZE  (80 * MAILBOX_BANKS)
#define MAILBOX_LINEAR (0x2000 + 80 * MAILBOX_BANK)
#define VAR_BANK      (MAILBOX_BANK + MAILBOX_BANKS)

#define GPR_BLOCK(b)  ((b) * 0x80 + 0x20)

/* The first block carries the name the runner looks for; the others only
   keep the linker from putting anything else in those banks. */
__at (GPR_BLOCK (MAILBOX_BANK))     char mailbox[80];
__at (GPR_BLOCK (MAILBOX_BANK + 1)) char mailbox_1[80];
__at (GPR_BLOCK (MAILBOX_BANK + 2)) char mailbox_2[80];
__at (GPR_BLOCK (MAILBOX_BANK + 3)) char mailbox_3[80];

/* After an overflow the latest characters go round this ring, so the
   "--- Summary" line survives (see ports/pic16-mbox/support.c).  Size a
   power of two; with the variables below it fills 70 of the bank's 80
   bytes. */
#define TAIL_SIZE 64
__at (GPR_BLOCK (VAR_BANK))                  char mailbox_tail[TAIL_SIZE];
__at (GPR_BLOCK (VAR_BANK) + TAIL_SIZE)      unsigned int mailbox_idx;
__at (GPR_BLOCK (VAR_BANK) + TAIL_SIZE + 2)  unsigned char mailbox_ovf;
__at (GPR_BLOCK (VAR_BANK) + TAIL_SIZE + 3)  unsigned char mailbox_tail_pos;
__at (GPR_BLOCK (VAR_BANK) + TAIL_SIZE + 4)  unsigned char prefix_pos;  /* prefix characters held back; 0xff: line is kept */
__at (GPR_BLOCK (VAR_BANK) + TAIL_SIZE + 5)  unsigned char skipping;    /* dropping the rest of a "Running " line */

static const char skip_prefix[] = "Running ";
#define SKIP_LEN 8

static void
mailbox_store (unsigned int idx, char c)
{
  unsigned int lin = MAILBOX_LINEAR + idx;
  FSR1H = lin >> 8;
  FSR1L = (unsigned char) lin;
  INDF1 = c;
}

static void
store (char c)
{
  if (mailbox_idx < MAILBOX_SIZE - 1)
    {
      mailbox_store (mailbox_idx, c);
      ++mailbox_idx;
      mailbox_store (mailbox_idx, '\0');
    }
  else
    {
      mailbox_ovf = 1;
      mailbox_tail[mailbox_tail_pos] = c;
      mailbox_tail_pos = (mailbox_tail_pos + 1) & (TAIL_SIZE - 1);
    }
}

void
_putchar (char c)
{
  unsigned char i;

  if (skipping)
    {
      if (c == '\n')
        {
          skipping = 0;
          prefix_pos = 0;
        }
      return;
    }
  if (prefix_pos != 0xff)
    {
      if (c == skip_prefix[prefix_pos])
        {
          if (++prefix_pos == SKIP_LEN)
            skipping = 1;
          return;
        }
      for (i = 0; i < prefix_pos; i++)   /* not a "Running " line: release */
        store (skip_prefix[i]);
      prefix_pos = 0xff;
    }
  store (c);
  if (c == '\n')
    prefix_pos = 0;
}

void
_initEmu (void)
{
  unsigned char i;

  mailbox_idx = 0;
  mailbox_store (0, '\0');
  mailbox_ovf = 0;
  for (i = 0; i < TAIL_SIZE; i++)
    mailbox_tail[i] = '\0';
  mailbox_tail_pos = 0;
  prefix_pos = 0;
  skipping = 0;
}

void
_exitEmu (void)
{
  __asm
    global  _exit
_exit:
    goto    _exit
  __endasm;
}
