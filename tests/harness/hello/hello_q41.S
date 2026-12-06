; hello_q41.S - "hello mailbox" for the simulator harness (PIC18F16Q41, pic-as).
;
; Mailbox protocol (tests/harness/README.md):
;   _mailbox      text buffer the program writes its output into, NUL-terminated
;   _mailbox_ovf  optional; non-zero when text did not fit (not used here)
;   _exit         the program spins here when it is done; runners stop on reaching it
;
; Build:  tools/pic-as-build.sh 18F16Q41 tests/harness/hello/hello_q41.S
; Run:    tools/run-sim.py --sim picsim|mdb --part 18F16Q41 build/harness/18F16Q41/hello_q41.hex

#include <xc.inc>

MBOX_SIZE   equ 32

        GLOBAL  _mailbox, _exit

; Banked RAM (BIGRAM class): the FSR reaches it with a full address, so no BANKSEL is needed below.
        PSECT   mbox,class=BIGRAM,space=1,noexec
_mailbox:       DS  MBOX_SIZE

        PSECT   resetVec,class=CODE,reloc=2
resetVec:
        goto    start

        PSECT   code
start:
        lfsr    0, _mailbox             ; FSR0 -> buffer (14-bit LFSR literal on this part)
        clrf    TBLPTRU, c
        movlw   high(msg)
        movwf   TBLPTRH, c
        movlw   low(msg)
        movwf   TBLPTRL, c
copy:
        tblrd*+                         ; TABLAT = next message byte
        movf    TABLAT, w, c
        movwf   POSTINC0, c
        bnz     copy                    ; stop after copying the NUL
_exit:
        bra     _exit

; Message in program memory, NUL-terminated (DB packs bytes on PIC18).
msg:
        DB      'h','e','l','l','o',' ','m','a','i','l','b','o','x',0x0A,0

        END     resetVec
