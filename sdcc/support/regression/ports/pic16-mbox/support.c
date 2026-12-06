/*-------------------------------------------------------------------------
  support.c - startup for PIC16 regression tests with a RAM mailbox

  Output goes into a RAM buffer instead of a UART, so the tests run on any
  simulator that can stop at a symbol and read memory: MPLAB X's simulator
  through mdb, or picsim.  The protocol (see tests/harness/README.md in the
  SDCC_PIC project):

    mailbox           char buffer, kept NUL-terminated after every character
    mailbox_ovf       set to 1 when a character did not fit
    mailbox_tail      ring of the characters written after an overflow
    mailbox_tail_pos  next write position in the ring
    _exit             code label reached when the test is done (spins there)

  The runner (tools/run-sim.py) stops at _exit and prints the buffer.

  This program is free software; you can redistribute it and/or modify it
  under the terms of the GNU General Public License as published by the
  Free Software Foundation; either version 2, or (at your option) any
  later version.
-------------------------------------------------------------------------*/

#pragma preproc_asm -
#pragma stack 0x200 255 /* set stack size to 255 bytes */

#include <pic18fregs.h>

/* The default device (18F46K22) powers up with the WDT enabled; tests run
   for millions of cycles, so turn it off ("WDTEN = OFF: watch dog timer is
   always disabled. SWDTEN has no effect", gputils p18f46k22.inc). */
#pragma config WDTEN = OFF
/* SDCC's code assumes the legacy instruction set (it warns when a device
   that has XINST is used without this). */
#pragma config XINST = OFF

/* All data of this file is linked at fixed addresses, 0xC78-0xEFF: general
   purpose RAM on the default device (banks C-E: GPRDataSector gprC, gprD,
   gprE in PIC18F46K22.PIC, PIC18F-K_DFP 1.17.312).  A different part must
   keep this range in GPR, or override it.

   - The mailbox spans banks, and gplink will not place a relocatable data
     section larger than one 256-byte bank.
   - None of it is in relocatable RAM: the stock pic16 port's support.c has
     no data, and some tests take fixed addresses without reserving them
     (bug2729218 writes 0xF0-0xF1), so the tests' own data must be laid out
     as it is there.
   - The range is clear of the stack above (0x200-0x2FE), of 0x300/0x304,
     which the bitfields-* tests take with __at on pic16, and of the bytes
     just past the stack, which bug-3563 overwrites (a compiler fault,
     PLAN.md Phase 2). */
#define MAILBOX_SIZE 512
__at(0xD00) char mailbox[MAILBOX_SIZE];

/* After an overflow the latest characters go round this ring, so the
   "--- Summary" line at the end of the output survives; the runner prints
   it after the truncated buffer.  Size: a power of two. */
#define TAIL_SIZE 128
__at(0xC80) char mailbox_tail[TAIL_SIZE];

__at(0xC78) unsigned int mailbox_idx;
__at(0xC7A) unsigned char mailbox_ovf;
__at(0xC7B) unsigned char mailbox_tail_pos;

/* The generated suites print "Running <test>" for every test function.
   Only "--- Running:", "--- FAIL" and "--- Summary" lines are read by the
   regression scripts, so these lines are dropped to save mailbox space:
   the first characters of each line are held back while they match. */
static const char skip_prefix[] = "Running ";
#define SKIP_LEN 8
__at(0xC7C) unsigned char prefix_pos;  /* prefix characters held back; 0xff: line is kept */
__at(0xC7D) unsigned char skipping;    /* dropping the rest of a "Running " line */

static void
store(char c)
{
  if (mailbox_idx < MAILBOX_SIZE - 1)
    {
      mailbox[mailbox_idx++] = c;
      mailbox[mailbox_idx] = '\0';
    }
  else
    {
      mailbox_ovf = 1;
      mailbox_tail[mailbox_tail_pos] = c;
      mailbox_tail_pos = (mailbox_tail_pos + 1) & (TAIL_SIZE - 1);
    }
}

void
_putchar(char c)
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
        store(skip_prefix[i]);
      prefix_pos = 0xff;
    }
  store(c);
  if (c == '\n')
    prefix_pos = 0;
}

void
_initEmu(void)
{
  unsigned char i;

  mailbox_idx = 0;
  mailbox[0] = '\0';
  mailbox_ovf = 0;
  for (i = 0; i < TAIL_SIZE; i++)
    mailbox_tail[i] = '\0';
  mailbox_tail_pos = 0;
  prefix_pos = 0;
  skipping = 0;
}

void
_exitEmu(void)
{
  __asm
    global  _exit
_exit:
    bra     _exit
  __endasm;
}
