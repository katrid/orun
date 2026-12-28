# Orbital — Context managers

**Framework:** Orbe
**Status:** Implemented in `orun/orbital/parser.py` and `orun/orbital/compiler.py`.

`with` runs a body under one or more context managers, such as a lock, a file or a transaction, and always releases them at the end. `async with` does the same for asynchronous managers. They compile to Python's `with` and `async with`, so any Python context manager works.

```ebnf
with-expression = "(", [ "async" ], "with", "(", with-item, { with-item }, ")",
                  expression, { expression }, ")" ;
with-item       = expression, [ "as", path ] ;
```

## Example

```lisp
; reports.orb
(fn write-report (rows: list)
    (with ((open-report) as report)
        (report.write rows)))
```

The first list holds the managers, and the rest is the body. `open-report` stands for any function available to the module that returns a context manager. The Python equivalent is:

```python
def write_report(rows):
    with open_report() as report:
        report.write(rows)
```

The manager list always has its own parentheses. `(with ((open-report)) ...)` calls `open-report` and uses its result, while `(with (open-report) ...)` uses `open-report` itself as the manager.

## Targets

`as` stores the value returned by the manager's `__enter__`. Omit it when the body does not need that value:

```lisp
(with (lock)
    (refresh-cache))
```

- The target is a name or a member path, such as `self.report`.
- A name stays defined after the `with`, because `with` does not create a scope.
- Assigning to a constant is a compile error, as with `set`.
- A variable named `as` cannot be used as a manager.

## Several managers

Separate managers with whitespace. Each can have its own target:

```lisp
(with (lock (open-report) as report)
    (report.write rows))
```

Managers are entered from left to right and exited in reverse order, like nested `with` forms. A manager can use the target of an earlier one. If entering a manager or assigning its target fails, the managers already entered are still exited.

## Return and exceptions

Managers are exited however the body ends:

| The body | `__exit__` receives | Afterwards |
| --- | --- | --- |
| Completes | Three `null` arguments | Execution continues after the `with` |
| Executes `return` | Three `null` arguments | The function returns the value |
| Raises an exception | Its type, value and traceback | The exception propagates, unless `__exit__` returns a true value |

When an inner manager suppresses an exception, the outer managers see a normal completion.

## Asynchronous managers

`async with` awaits the manager's `__aenter__` and `__aexit__`:

```lisp
(async fn fetch-orders ()
    (async with ((open-session) as session)
        (return (await (session.fetch-orders)))))
```

It is valid only directly inside an `async fn`. Elsewhere, including in a lambda inside an `async fn`, it is a syntax error.

Plain `with` is also allowed in an `async fn` and always uses the synchronous protocol. All managers in one form use the same protocol, so nest the forms to combine both:

```lisp
(async fn sync-orders ()
    (with (lock)
        (async with ((open-session) as session)
            (await (session.sync)))))
```

See [Async functions](async.md) for `async fn` and `await`.

## Where with can be used

`with` and `async with` are statements and have no value. `(let x (with ...))` is a compile error, and so is using either in an ordinary lambda. Assign the result inside the body or return it from a function.

In a property accessor, `with` can be the last form. The last expression of its body is then the accessor's result:

```lisp
(type Report
    (property content: string
        (get (=> (with ((open-report) as report)
            (report.read))))))
```

## Writing a manager

A manager is any object with `__enter__` and `__exit__`, or `__aenter__` and `__aexit__` for `async with`. Orbital reserves names starting with `__`, so these methods cannot be written in Orbital. Define the manager in Python, for example with `contextlib`, and make it available to the module:

```python
from contextlib import contextmanager

import orun.orbital.importer
orun.orbital.importer.install()

import reports


@contextmanager
def open_report():
    with open('report.txt', 'w') as file:
        yield file


reports.open_report = open_report
reports.write_report('Total: 10')
```
