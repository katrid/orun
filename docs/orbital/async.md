# Orbital — Async functions

**Framework:** Orbe
**Status:** Implemented in `orun/orbital/parser.py` and `orun/orbital/compiler.py`.

`async fn` defines an asynchronous function. `await` waits for an asynchronous call and gives its result. They compile to Python's `async def` and `await`, so Orbital and Python functions can await each other.

```ebnf
async-function   = "(", [ "static" ], "async", "fn", identifier, parameter-list,
                   [ ":", type-expression ], expression, { expression }, ")" ;
await-expression = "(", "await", expression, ")" ;
```

## Example

```lisp
; sales.orb
(async fn get-rate (): decimal
    (return 0.10))

(async fn calculate-tax (total: decimal): decimal
    (return (* total (await (get-rate)))))
```

`(await (get-rate))` calls `get-rate`, waits for it, and evaluates to the value it returns. The return annotation describes that value, not the awaitable.

As with `fn`, a value is returned only through `return`. Without one, the awaited result is `null`.

## Calling from Python

Calling an async function returns a coroutine. Await it, or run it with `asyncio.run` from synchronous code:

```python
import asyncio
from decimal import Decimal

import orun.orbital.importer
orun.orbital.importer.install()

import sales

asyncio.run(sales.calculate_tax(Decimal('100')))   # Decimal('10.00')
```

Orbital does not start an event loop itself.

## Where await can be used

`await` is an expression, so inside an `async fn` it works in arguments, `let`, `set`, `if`, `while`, `for`, `collect` and `return`:

```lisp
(async fn load-totals (ids: list): list
    (return (collect (id in ids)
        (await (fetch-total id)))))
```

Here `fetch-total` stands for any async function available to the module. The calls run one after another.

It is a syntax error anywhere else:

| Location | Alternative |
| --- | --- |
| Top level of a module | Move it into an `async fn` |
| A regular `fn` | Declare it `async fn` |
| A lambda, even inside an `async fn` | Use a named `async fn` |
| A parameter default | Await in the function body |
| A property accessor or a `let` inside a type | Use an async method |

## Methods

Functions inside a `type` or `class` can be async. `self` is implicit, as in other methods. With `static`, the order is `static async fn`.

```lisp
(type Order
    (let total: decimal 0)

    (static async fn default-total (): decimal
        (return 10.00))

    (async fn load ()
        (set self.total (await (self.default-total)))))
```

## Forgetting await

Without `await`, the call returns a coroutine and the function body does not run:

```lisp
(let rate (get-rate))            ; a coroutine, not a decimal
(let rate (await (get-rate)))    ; 0.10
```

The compiler does not report this. Python emits a `RuntimeWarning: coroutine ... was never awaited`.

## Running calls concurrently

Orbital has no builtin for concurrent calls. Python code can provide one, such as `asyncio.gather`:

```python
sales.gather = asyncio.gather
```

```lisp
(async fn load-both ()
    (return (await (gather (get-rate) (get-rate)))))
```
