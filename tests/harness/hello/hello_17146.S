; hello_17146.S - "hello mailbox" for the simulator harness (PIC16F17146, pic-as).
;
; Same mailbox protocol as hello_q41.S (tests/harness/README.md).
;
; Build:  tools/pic-as-build.sh 16F17146 tests/harness/hello/hello_17146.S
; Run:    tools/run-sim.py --sim picsim|mdb --part 16F17146 build/harness/16F17146/hello_17146.hex

#include <xc.inc>

MBOX_SIZE   equ 32

        GLOBAL  _mailbox, _exit

; Banked GPR. FSR addresses 0x0000-0x1FFF are the traditional/banked data memory
; (DS40002343F §9.6.1, p.56), so the symbol's linked address can be loaded into FSR0 directly.
        PSECT   udata_bank0
_mailbox:       DS  MBOX_SIZE

; PUTC c: append one character to the mailbox through FSR0.
PUTC    MACRO   c
        movlw   c
        movwi   FSR0++
        ENDM

        PSECT   resetVec,class=CODE,delta=2
resetVec:
        goto    start

        PSECT   code
start:
        movlw   low(_mailbox)
        movwf   FSR0L
        movlw   high(_mailbox)
        movwf   FSR0H
        PUTC    'h'
        PUTC    'e'
        PUTC    'l'
        PUTC    'l'
        PUTC    'o'
        PUTC    ' '
        PUTC    'm'
        PUTC    'a'
        PUTC    'i'
        PUTC    'l'
        PUTC    'b'
        PUTC    'o'
        PUTC    'x'
        PUTC    0x0A
        PUTC    0
_exit:
        goto    _exit

        END     resetVec
