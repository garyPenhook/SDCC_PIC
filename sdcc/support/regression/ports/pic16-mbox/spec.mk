# Regression test specification for pic16 with a RAM mailbox instead of a UART.
#
# Runs under picsim (fast) or MPLAB X's simulator through mdb (slow start, every
# part), via the SDCC_PIC project's tools/run-sim.py.  See support.c for the
# mailbox protocol.
#
#   make test-pic16-mbox                            18F46K22 under picsim
#   make test-pic16-mbox SDCC_PIC_SIM=mdb           same under mdb
#   make test-pic16-mbox SDCC_PIC_PART=18F26K22     another part both know
#
# The part must be one today's toolchain can build for and the chosen simulator
# models, with GPR at the mailbox address (support.c).  The default, 18F46K22,
# has the flash (64 KB) and RAM of the stock pic16 port's 18F4620, so the same
# tests fit; the 32 KB / 1.5 KB 18F45K22 runs out of memory on several.

SDCC_PIC_PART ?= 18F46K22
SDCC_PIC_SIM ?= picsim
SDCC_PIC_RUNSIM ?= $(top_srcdir)/../tools/run-sim.py

# Part name for sdcc's -p option: lower case, no "PIC" prefix.
SDCC_PIC_PART_LC := $(shell echo '$(SDCC_PIC_PART)' | tr 'A-Z' 'a-z' | sed 's/^pic//')

EMU = $(PYTHON) $(SDCC_PIC_RUNSIM)
EMU_FLAGS = --sim $(SDCC_PIC_SIM) --part $(SDCC_PIC_PART)
EMU_INPUT =

# mdb needs ~30-60 s just to start; the framework's default is 180 s in all.
ifeq ($(SDCC_PIC_SIM),mdb)
  SIM_TIMEOUT = 600
endif

ifndef SDCC_BIN_PATH
  ifndef CROSSCOMPILING
    SDCCFLAGS += --nostdinc -I$(top_srcdir)/device/include/pic16 -I$(top_srcdir)/device/non-free/include/pic16 -I$(top_srcdir)
    LINKFLAGS += --nostdlib -L$(top_builddir)/device/lib/build/pic16 -L$(top_builddir)/device/non-free/lib/build/pic16
  else
    SDCCFLAGS += --use-non-free
  endif
else
  SDCCFLAGS += --use-non-free
endif

ifdef CROSSCOMPILING
  SDCCFLAGS += -I$(top_srcdir)
endif

SDCCFLAGS += -mpic16 -p$(SDCC_PIC_PART_LC) --less-pedantic
SDCCFLAGS += --no-peep
SDCCFLAGS += --no-warn-non-free
# -Wl-m: gplink writes <name>.map, where run-sim.py finds _mailbox and _exit.
LINKFLAGS += -Wl-m libsdcc.lib libc.lib libm.lib

OBJEXT = .o
BINEXT = .hex

EXTRAS = $(PORT_CASES_DIR)/testfwk$(OBJEXT) $(PORT_CASES_DIR)/support$(OBJEXT)

%$(BINEXT): %$(OBJEXT) $(EXTRAS)
	$(SDCC) $(SDCCFLAGS) $(LINKFLAGS) $(EXTRAS) $< -o $@

%$(OBJEXT): %.c
	$(SDCC) $(SDCCFLAGS) -c $< -o $@

$(PORT_CASES_DIR)/%$(OBJEXT): $(PORTS_DIR)/$(PORT)/%.c
	$(SDCC) $(SDCCFLAGS) -c $< -o $@

.PRECIOUS: gen/pic16-mbox/testfwk.o gen/pic16-mbox/support.o

$(PORT_CASES_DIR)/%$(OBJEXT): fwk/lib/%.c
	$(SDCC) $(SDCCFLAGS) -c $< -o $@

_clean:
