# Orbital — Console

**Framework:** Orbe
**Status:** Implemented in `orun/orbital/console.py`.

## print

Writes values to standard output, separated by spaces, and ends the line.

```ebnf
print-call = "(", "print", { expression }, ")" ;
```

```lisp
(print value...)
```

**Returns** `null`.

```lisp
(print "Total:" 12.50 3)     ; Total: 12.50 3
(print)                      ; (an empty line)
(print true false null)      ; true false null
(print 'it\'s')              ; it's
```

Values are written as Orbital spells them:

| Value | Written as |
| --- | --- |
| string | its text, without quotes |
| `true`, `false` | `true`, `false` |
| `null` | `null` |
| decimal | its digits, keeping the scale: `12.50` |
| anything else | its text representation |

`print` takes positional arguments only; a named argument is a compile error.

Output goes to the current `sys.stdout` of the Python process, so a host application or a test can capture it with `contextlib.redirect_stdout`.

## Example

`tests/test_orbital/examples/invoice.orb` is a complete program that prints an invoice. Its expected output is in `invoice.out`, next to it, and `tests/test_orbital/test_examples.py` checks the two match.
