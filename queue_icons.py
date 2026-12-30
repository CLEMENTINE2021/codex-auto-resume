"""Original 16-pixel queue icons. Dots are transparent, other cells are palette keys."""

import re
import tkinter as tk

_PALETTE = {
    "K": "#181818", "D": "#525252", "S": "#858585", "A": "#c0c0c0", "W": "#ffffff",
    "C": "#bdffff", "U": "#4b9ef5", "B": "#1648dc", "N": "#000080",
    "P": "#fff5aa", "Y": "#ffdf00", "O": "#e18c00", "M": "#8c4800",
    "L": "#8dff8a", "G": "#00ad28", "F": "#006a17",
    "R": "#ed1717", "H": "#ff8585", "E": "#990000",
}

# Each column in the strip is one icon. Keep the labels in sync with the scheduler.
_STRIP = """\
waiting          sending          retrying         editing          done             failed           warning
..KKKKKKKKKKKK.. ................ ................ ...........KK... ................ .....DDDDDD..... ................
..KWAASSSSSSDK.. ................ .....NNNNN...N.. ..........KHRK.. .............FF. ...DDHRRRRRED... .......KK.......
..DKKKKKKKKKKD.. KKKKKKKKKKKKK... ...NNWWCUUNNUN.. .........KWHREK. ............FLF. ..DHRRRRRRREED.. ......KPYK......
...KWCCCCCCAK... KWPPPPPPPPWWK... ..NWWUBBBUUCUN.. ........KWAWREK. ...........FLGF. .DHRRRRRRRRREED. ......KWYK......
...KWYYYYYOAK... KAWPPPPPPWPAK... ..NUUBNNNUBUUN.. .......KOWAKKK.. ..........FLGGF. .DRWWRRRRRRWWED. .....KPYYOK.....
....KWYYYOAK.... KPAWPPPPWPPYK... .NCUBN..NUUUBN.. ......KYYOMK.... .........FLGGF.. DRRRWWRRRRWWREEK .....KWKKYK.....
.....KWYOAK..... KPPAWPPWPPNYK... .NUBN..NUUUBBN.. .....KPYOMK..... ........FLGGF... DRRRRWWRRWWRREEK ....KPYKKYOK....
......KWAK...... KPPPAWWAPPNN.... .NUBN.NNNNNNNN.. ....KPYOMK...... .FF....FLGGF.... DRRRRRWWWWRRREEK ....KWYKKYYK....
......KWAK...... KPPPAAPPPPNUN... .NUBN........... ...KPYOMK....... .FLF..FLGGF..... DRRRRRWWWWRRREEK ...KPYYKKYYOK...
.....KWCYAK..... KPPANNNNNNNUUN.. .NUBN.......NN.. ..KPYOMK........ .FGLFFLGGF...... DRRRRWWRRWWRREEK ...KWYYKKYYYK...
....KWCCYCAK.... KPPAUWWWWWWUUUN. .NBUBN.....NUN.. ..KWWMK......... .FGGLGGGF....... DERRWWRRRRWWREEK ..KPYYYYYYYYOK..
...KWCCYYOCAK... KKKKNUUUUUUUUBBN ..NBUUNNNNUBN... .KWPYK.......... ..FGGGGF........ .ERWWRRRRRRWWEK. ..KWYYYKKYYYYK..
...KWYYYYOOAK... ....NBBBBBBBBBN. ...NBBUUUBBN.... .KKPK........... ...FGGF......... .KEERRRRRRREEEK. .KPYYYYKKYYYYOK.
..DKKKKKKKKKKD.. ....NNNNNNNBBN.. ....NNBBBBN..... .KKK............ ....FF.......... ..KEEEEEEEEEEK.. .KWYYYYYYYYYYOK.
..KWAASSSSSSDK.. ..........NBN... ......NNNN...... .K.............. ................ ...KKEEEEEEKK... KYYYYYOOOOOOOOOK
..KKKKKKKKKKKK.. ..........NN.... ................ ...SSSSSSSSSSSS. ................ .....KKKKKK..... KKKKKKKKKKKKKKKK
"""


def status_icons(master, size):
    """Build one shared image per state at startup, including fractional display scales."""
    icons = _read_strip(master, size, _STRIP)
    icons["cli_queued"] = icons["waiting"]
    icons["session_wait"] = icons["waiting"]
    icons["account_error"] = icons["failed"]
    icons["provider_error"] = icons["failed"]
    icons["in_cli"] = _pixel_image(master, size, _TERMINAL.splitlines())
    return icons


def _read_strip(master, size, strip, gap=0):
    cells = [line.split() for line in strip.splitlines()]
    return {name: _pixel_image(master, size, rows, gap) for name, *rows in zip(*cells, strict=True)}


def _pixel_image(master, size, rows, gap=0):
    image = tk.PhotoImage(master=master, width=size + gap, height=size)
    indices = [int((i + .5) * len(rows) / size) for i in range(size)]
    for y, sy in enumerate(indices):
        line = "".join(rows[sy][x] for x in indices)
        for run in re.finditer(r"[^.]+", line):
            image.put((tuple(_PALETTE[c] for c in run[0]),), to=(run.start(), y))
    return image


# Toolbar and context menu glyphs, drawn on the same grid as the queue states.
_TOOLS = """\
new              cancel           duplicate        copy             search           globe
................ ................ ................ ................ ................ .....NNNNNN.....
......FFFF...... ................ .KKKKKKKK....... .....KKKKKKKK... ...DDDDD........ ...NNCCCCUUNN...
.....FLGGGF..... ..EE......EE.... .KWWWWWWK....... ..KKKSPPPPPPKK.. ..DCCCCCD....... ..NUUGFFCUUUBN..
.....FLGGGF..... .EHRR....RHRE... .KWBBBBWKK...... .KYYSPWWWWWWPK.. .DCWWWCCCD...... .NULFGGGFUUUBBN.
.....FLGGGF..... .ERHRE..ERERE... .KWWWWWWKDK..... .KYWKKKKKKKKWK.. .DCWCCCCUD...... .NUFGGLGFUCCUBN.
..FFFFLGGGFFFF.. ..ERHREERERE.... .KWBBBWWKKKKKKK. .KYWWWWWWWWWYK.. .DCWCCCCUD...... NULFGGFFUUUUCUBN
.FLLLLLGGGGGGGF. ...ERHRRERE..... .KWWWWKWWWWWWWK. .KYWNNNNNNWWYK.. .DCCCCCUUD...... NUCFFUUUUGGUUUBN
.FGGGGGGGGGGGGF. ....ERHRRE...... .KWBBBKWWNNNNWK. .KYWWWWWWWWWYK.. .DCCCUUUBD...... NCCCFFUUFLLGFUBN
.FGGGGGGGGGGGGF. ....ERHRRE...... .KWWWWKWWWWWWWK. .KYWNNNNNNWWYK.. ..DUUUBBDK...... NUCCUFUFGGGGFFBN
.FGGGGGGGGGGGGF. ...ERHRRERE..... .KWBBBKWWNNNNWK. .KYWWWWWWWWWYK.. ...DDDDDASK..... NUUUUUUUFGLGFFBN
..FFFFLGGGFFFF.. ..ERHREERERE.... .KWWWWKWWWWWWWK. .KYWNNNNWWWWYK.. ........KSKK.... NUBUUUUUGGGFUBBN
.....FLGGGF..... .ERHRE..ERERE... .KKKKKKWWNNNNWK. .KYWWWWWWWWWYK.. .........KNBN... .NBUUCUUGGFUBBN.
.....FLGGGF..... .ERRE....ERRE... ......KWWWWWWWK. .KYYYYYYYYYYYK.. ..........NUBN.. .NBBUUUUGFUBBBN.
.....FLGGGF..... ..EE......EE.... ......KWWWWWAAK. .KKKKKKKKKKKKK.. ...........NUBN. ..NBBUUUUUBBBN..
......FFFF...... ................ ......KKKKKKKKK. ................ ............NBN. ...NNBBBBBBNN...
................ ................ ................ ................ .............N.. .....NNNNNN.....
"""

_TERMINAL = """\
.KKKKKKKKKKKKKKKKKKK....
KWWWWWWWWWWWWWWWWWWAK...
KWAAAAAAAAAAAAAAAAASK...
KWSDDDDDDDDDDDDDDSASK...
KWSKKKKKKKKKKKKKKWASK...
KWSKNNNNNNNNNNNNKWASK...
KWSKNWNNNNNNNNNNKWASK...
KWSKNNWNNNNNNNNNKWASK...
KWSKNNNWNNNNNNNNKWASK...
KWSKNNWNNNNNNNNNKWASK...
KWSKNWNNLLLNNKKKKKKASK..
KWSKNNNNNNNKKPPPPPPKK...
KWSKKKKKKKKPYYYYYYYYOK..
KWWWWWWWWKPYYWWKKWWYOOK.
KWAAAAAAKPYYWWWWWWWWYOOK
KWAAAAAAKPYWWWWKWWWWWYOK
KASSSSSSKPYWWWWKWWRWWYOK
.KKKKKKKKPYWKWWKRRWWKYOK
....KWAAKPYWWWWRWWWWWYOK
...KWWWWKPYWWWWWWWWWWYOK
..KWAAAAAKYYWWWWWWWWYOK.
..KSSSSSSSKYYWWKKWWYOK..
...KKKKKKKKKKYYYYYYKK...
.............KKKKKK.....
"""


def tool_icons(master, p):
    icons = _read_strip(master, p(16), _TOOLS, gap=p(5))
    icons["terminal"] = _pixel_image(master, p(24), _TERMINAL.splitlines())
    icons["empty"] = _pixel_image(master, p(60), _TERMINAL.splitlines())
    return icons


def checkbox_icons(master, size, gap):
    strip = """\
empty          checked        disabled
DDDDDDDDDDDDDD DDDDDDDDDDDDDD SSSSSSSSSSSSSS
DKKKKKKKKKKKKA DKKKKKKKKKKKKA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWWWWWWWWWWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWWWWWWWWNWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWWWWWWWNNWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWWWWWWNNNWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWNWWWWNNNWWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWNNWWNNNWWWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWNNNNNNWWWWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWNNNNWWWWWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWWNNWWWWWWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWWWWWWWWWWA SAAAAAAAAAAAAS
DKWWWWWWWWWWWA DKWWWWWWWWWWWA SAAAAAAAAAAAAS
SAAAAAAAAAAAAA SAAAAAAAAAAAAA SSSSSSSSSSSSSS"""
    return _read_strip(master, size, strip, gap=gap)
