# Orbital — Core Language Grammar

**Framework:** Orbe  
**Source extension:** `.orb`  
**Status:** Draft specification.

Orbital is a Lisp-inspired, statically annotatable language for enterprise application development. This document defines the core programming operations and the model-definition syntax supplied by the Orbe ORM.

Administrative resource definitions belong to the modules that provide them and are intentionally outside this specification. Their forms are handled through the language extension registry, not through changes to the central parser.

## 1. Architecture

The language has three distinct levels:

1. **Reader:** recognizes atoms and balanced S-expressions without understanding their business purpose.
2. **Semantic compiler:** resolves built-in forms, registered definition handlers, symbols, references and types.
3. **Runtime:** evaluates authorized operations and invokes the relevant Orbe services.

The core reader does not need to know the semantics of model definitions or module-specific resource forms.

A module may register new definitions, functions, decorators and types. It must not redefine the fundamental syntax or silently override core forms.

## 2. EBNF notation

| Notation | Meaning |
| --- | --- |
| `"token"` | Literal token |
| `'token'` | Literal token (used when the token is a double quote) |
| `a, b` | Sequence |
| `a \| b` | Alternative |
| `[ a ]` | Optional |
| `{ a }` | Repetition |
| `( a )` | Grouping |
| `;` | End of production |

## 3. Lexical grammar

```ebnf
letter          = "A" … "Z" | "a" … "z" ;
digit           = "0" … "9" ;
name-char       = letter | digit | "_" ;
identifier      = ( letter | "_" ), { name-char },
                  { "-", name-char, { name-char } } ;

path            = identifier, { ".", identifier } ;
reference       = "#", path ;
decorator-name  = "@", identifier ;

integer         = [ "-" ], digit, { digit } ;
decimal         = integer, ".", digit, { digit } ;
boolean         = "true" | "false" ;
null            = "null" ;
string          = double-quoted | single-quoted ;
double-quoted   = '"', { string-char | "'" | escape }, '"' ;
single-quoted   = "'", { string-char | '"' | escape }, "'" ;
string-char     = ? any character except '"', "'", "\" or a control character ? ;
escape          = "\", ( '"' | "'" | "\" | "/" | "b" | "f" | "n" | "r" | "t"
                       | "u", hex-digit, hex-digit, hex-digit, hex-digit ) ;
hex-digit       = digit | "A" … "F" | "a" … "f" ;
literal         = string | integer | decimal | boolean | null ;

operator        = "+" | "-" | "*" | "/" | "%" | "=" | "!="
                | "==" | "<" | "<=" | ">" | ">=" | "=>" | "|>" ;

keyword         = ":", identifier ;
comment         = ";", { ? any character except newline ? } ;
```

Lexical rules:

- Parentheses and colons delimit tokens. Otherwise, separate adjacent tokens with whitespace.
- Comments start with a semicolon outside a string and extend to the end of the line.
- Indentation has no grammatical meaning. Four spaces are recommended.
- Strings are delimited by double quotes (`"`) or single quotes (`'`); both kinds are equivalent. Unlike most Lisps, `'` is not a quote operator.
- Strings use JSON escapes, plus `\'`. Either quote may appear unescaped inside a string delimited by the other, or escaped inside either kind. Control characters, including newlines, must be escaped.
- Numbers retain their textual representation until typed.
- Use kebab-case for variables, methods and resource identifiers; PascalCase for ordinary named types.
- The literals `true`, `false` and `null` are reserved and cannot be used as unqualified declaration names.
- The `#` and `@` prefixes must be contiguous with their identifier.
- A minus attached to a number denotes its sign; a standalone minus is an operator.
- Hyphens inside identifiers are part of the name, not subtraction.
- A `#` prefix makes the entire dotted name a single registry reference. For example, `#res.partner` identifies a model and `res.partner` reads a member in an expression.

```lisp
42
-12
12.50
"Cliente"
'Cliente'
"it's"
'say "hi"'
'it\'s'
true
null
customer-name
#res-partner
self.total
Partner.get
event.next
```

These paths are represented as individual lexical symbols. Their resolution occurs during semantic analysis.

## 4. Generic reader grammar

```ebnf
source          = { sexpr } ;
sexpr           = atom | form ;
atom            = literal | path | reference | decorator-name
                | ":" | operator ;
form            = "(", { sexpr }, ")" ;
```

The reader accepts empty lists and lists without a symbolic head, because they may represent parameter lists or other structured syntax. A call or expression has stricter rules.

For example:

```lisp
(async fn add (a: int b: int): int
    (return (+ a b)))
```

The generic reader produces nested lists, symbols, literal values and punctuation, with source spans. It neither resolves definitions nor evaluates them.

A backend may normalize these generic reader nodes into specialized abstract syntax trees:

```text
Reader AST → Semantic AST → Python AST / authorized runtime
```

The following productions specify the semantic grammar of recognized core forms. They are not a requirement to hardcode each form into the generic reader.

## 5. Core program and expressions

```ebnf
program         = { declaration | expression } ;
declaration     = decorated-function | decorated-type | decorated-class
                | model-definition | model-extension
                | root-rule-definition ;

expression      = literal | path | reference
                | binding | constant | assignment | conditional | return-expression
                | lambda | await-expression | while-expression
                | for-expression | collect-expression | with-expression | membership | call ;

call            = "(", call-head, { expression },
                  { named-argument }, ")" ;
call-head       = path | operator ;
named-argument  = keyword, expression ;
```

Reserved core heads must be handled before generic calls. An invalid reserved form must not fall back to a generic call. A registered extension head is dispatched to its registered semantic handler. An unknown head is a semantic error unless it resolves to an authorized callable.

Declaration forms are valid only in declaration contexts. Control forms also have contextual restrictions; for example, `return` is valid only in a function body or supported lambda context.

## 6. Variables and assignment

```ebnf
binding         = "(", "let", identifier,
                  [ ":", type-expression ], expression, ")" ;

constant        = "(", "const", identifier,
                  [ ":", type-expression ], expression, ")" ;

assignment      = "(", "set", path, expression, ")" ;
```

### Inferred variable

```lisp
(let quantity 10)
(let price 25.50)
(let total (* quantity price))
```

### Typed variable

```lisp
(let quantity: int 10)
(let total: decimal 0)
(let customer: #res-partner (get-customer))
```

### Assignment

```lisp
(set quantity (+ quantity 1))
(set total (* quantity price))
(set self.state "approved")
```

`let` introduces a binding; `set` updates an existing assignable target. Assignments must preserve the target type and respect scope, model mutability and authorization. At type, class or model level, a `let` with a type declares an instance attribute, and one without a type declares a class attribute.

### Constants

```lisp
(const tax-rate: decimal 0.10)

(async fn calculate-tax (total: decimal): decimal
    (return (* total tax-rate)))
```

`const` introduces a binding that cannot change. The type is optional and the value is required. The value can be any expression, and is evaluated where the definition appears, as with `let`.

The compiler rejects these programs with an `OrbitalCompileError`:

```lisp
(const tax-rate 0.10)
(set tax-rate 0.20)              ; cannot assign to constant 'tax-rate'
```

```lisp
(const tax-rate 0.10)
(let tax-rate 0.20)              ; constant 'tax-rate' cannot be redefined
```

```lisp
(let tax-rate 0.10)
(const tax-rate 0.20)            ; constant 'tax-rate' is already defined in this scope
```

Constants can also be members of a type or class:

```lisp
(type Invoice
    (const tax-rate 0.10)
    (let total: decimal 0)
    (async fn tax (): decimal
        (return (* self.total self.tax-rate))))
```

Constant rules:

- The check is at compile time only. A constant compiles to an ordinary Python variable, so Python code can still change it.
- A module, a function, a lambda and a type or class body each have their own scope. `if`, `while`, `for`, `collect` and `with` do not, so a constant can be defined only once across the branches of an `if`.
- An inner scope can reuse the name for its own `let`, `const` or parameter. `set` without such a definition refers to the outer constant and is rejected, even if the constant is defined later in the file.
- For members, the compiler checks `(set self.tax-rate ...)` inside the type or class and `(set Invoice.tax-rate ...)`. This includes constants inherited from a type or class in the same file. A descendant can redefine an inherited constant. It does not detect assignment through another variable, such as `(set invoice.tax-rate ...)`.
- Only the binding is constant. If the value is an object, its members can still be assigned.

## 7. Operators

Operators use prefix notation. The following operand arities are proposed semantic contracts; the existing generic-call parser does not enforce every operator's arity or type.

### Arithmetic

```lisp
(+ a b)
(- a b)
(- a)
(* quantity price)
(/ total quantity)
(% number 2)
```

### Comparison

```lisp
(= state "draft")
(!= state "cancelled")
(> total 1000)
(>= quantity 10)
(< price limit)
(<= quantity available)
```

Use `=` as the canonical comparison operator, not assignment. The historical lexer also accepts `==`; its status as a supported alias is pending.

### Membership

```ebnf
membership      = "(", "in", expression, expression, ")" ;
```

`(in value container)` evaluates both operands once, from left to right, and returns a `bool` with the same result as Python's `value in container`. Use `(not (in value container))` for Python's `value not in container`.

```lisp
; Assume states contains "draft" and "approved".
(in "draft" states)             ; true
(not (in "cancelled" states))   ; true

; Assume fields maps the single key "state" to "draft".
(in "state" fields)             ; true
(in "draft" fields)             ; false

(in "bit" "orbital")            ; true
(in "Bit" "orbital")            ; false
(in "" "orbital")               ; true
```

- Lists and tuples match elements by identity or equality. Sets use Python's set membership rules. Dictionaries test keys by default.
- Strings test for a case-sensitive substring. The empty string occurs in every string.
- For custom containers, follow Python's membership protocol. Use `__contains__` when defined, otherwise try iteration, then indexed access via `__getitem__` starting at zero. An iterator advances through the first match or until exhaustion.
- Propagate membership errors. For example, `(in 1 "123")` and `(in "draft" null)` raise `TypeError`.

The reader treats `in` as a symbol. In expression head position it requires exactly two positional operands. In `(for (item in items) ...)` and `collect`, it remains the binding separator described in §12.

### Logical operations

```lisp
(and active (> total 0))
(or approved authorized)
(not cancelled)
```

Proposed contracts: arithmetic operates on compatible numbers; relational comparisons require compatible operands; logical forms require booleans, with short-circuit evaluation for `and` and `or`. `not` requires exactly one operand.

## 8. Conditional and return

```ebnf
conditional       = "(", "if", expression, expression,
                    [ expression ], ")" ;
return-expression = "(", "return", [ expression ], ")" ;
```

```lisp
(if (> total limit)
    (return "approval-required")
    (return "approved"))
```

```lisp
(if (not active)
    (return))
```

Each conditional branch contains one expression. A dedicated multi-expression block form has not yet been approved. A function body already permits multiple expressions, in source order.

Conditions should evaluate to booleans. The optional else branch and the value of a conditional used as an expression need a finalized runtime contract; syntax alone does not establish its result.

## 9. Types

```ebnf
type-expression = identifier | reference
                | "(", identifier, type-argument,
                  { type-argument }, ")" ;
type-argument   = type-expression | integer ;
```

Illustrative built-in types:

| Type | Description |
| --- | --- |
| `bool` | Boolean |
| `int` | Integer |
| `decimal` | Decimal number |
| `string` | String |
| `#res-partner` | Reference to a registered model type |
| `(list #sale-order)` | Parameterized collection type |
| `(decimal 15 2)` | Decimal precision and scale |

Type constructors must be registered and validate their argument counts and values. The grammar permits other named types without asserting that they are registered.

### Runtime type inspection

```lisp
(typeof total)
(isinstance customer Customer)
(isinstance customer #res-partner)
(issubclass SpecialCustomer Customer)
```

`typeof` accepts one expression. Its exact runtime result representation depends on the type system.

The following core builtin calls test runtime type relationships:

```ebnf
instance-test = "(", "isinstance", expression, expression, ")" ;
subclass-test = "(", "issubclass", expression, expression, ")" ;
```

- `isinstance` returns `bool`: true when the first argument is an instance of the class supplied as the second argument, including instances of subclasses; otherwise false.
- `issubclass` returns `bool`: true when the first argument is a subclass of the second argument, including the same class; otherwise false.
- The class arguments are runtime expressions that must resolve to authorized class objects. A registered model reference may be used as a class argument when the ORM resolves it to a model class.
- Both builtins require exactly two positional arguments. Strings naming classes, parameterized type expressions, tuples or unions of classes are not accepted as class arguments by this contract.
- An invalid class argument is an error, not a false result.

These are reserved core builtin names. They use the ordinary call syntax and are validated by the semantic compiler and runtime rather than introducing special reader forms. Their Python-compatible semantics and implementation requirements are defined in [Runtime](runtime.md#runtime-type-checks). Both builtins are specified; compiler and runtime support is pending.

## 10. Functions

Prefer `async fn`, the standard way to define functions and methods. Plain `fn` remains valid and is needed for code that cannot use `await`: the top level of a module, lambdas, property accessors and parameter defaults can call only synchronous functions.

The canonical definition keyword is `fn`. Neither `defn` nor `defun` is part of the core grammar.

```ebnf
decorated-function = { decorator }, function-definition ;

function-definition = "(", [ "static" ], [ "async" ], "fn",
                      identifier, parameter-list,
                      [ ":", type-expression ],
                      expression, { expression }, ")" ;

parameter-list  = "(", { parameter }, ")" ;
parameter       = identifier, ":", type-expression,
                  [ "=", expression ] ;
```

### Function

```lisp
(async fn calculate-total (quantity: int price: decimal): decimal
    (return (* quantity price)))
```

### Function invocation

```lisp
(async fn show-total ()
    (print (await (calculate-total 10 25.50))))
```

Calling an asynchronous function gives an awaitable, so its result is read with `await`. A synchronous function is called without it: `(calculate-total 10 25.50)`.

### Default parameters

```lisp
(async fn calculate-discount (total: decimal rate: decimal = 0.10): decimal
    (return (* total rate)))
```

### Static functions and await

```lisp
(static async fn validate (value: decimal): bool
    (return (> value 0)))

(async fn find-partner (id: int): #res-partner
    (return (await (Partner.get id))))
```

```ebnf
await-expression = "(", "await", expression, ")" ;
```

Function rules:

- Parameters always have a type annotation.
- Required parameters precede defaulted parameters.
- Parameter names must be unique.
- The parameter list is mandatory, including `()` for no parameters.
- Use an explicit result type for functions that return values.
- Modifier order is fixed: `static async fn`, not `async static fn`.
- `await` is valid only within an asynchronous context. A nested synchronous lambda does not inherit the surrounding asynchronous context.
- The asynchronous return annotation describes the awaited result, not the awaitable wrapper.

Defaults and the static and asynchronous modifiers are implemented by the parser and the Python compiler. See [Async functions](async.md) for `async fn` and `await`.

### Method binding and implicit symbols

A method's parameter list describes the arguments supplied by the caller. Orbital binds the receiver when the method is called, so developers omit it from the declaration and tools can read the public signature directly. For example, `(fn approve () ...)` takes no caller arguments even when its body uses `self`.

**Implementation status.** Instance methods and property accessors already receive `self`, and `static fn` is supported. The rules below specify implicit `cls`, the two binding decorators and the associated compiler checks for future implementation.

| Declaration | Implicit `self` | Implicit `cls` |
| --- | --- | --- |
| Module-level function | No | No |
| Instance method | Current instance | Runtime class of the instance |
| Instance property getter or setter | Current instance | Runtime class of the instance |
| Method with `(@classmethod)` | No | Class receiving the call |
| Method with `(@staticmethod)` or `static fn` | No | No |

These rules apply to methods in `type`, `class`, `model` and `extend`. An inherited class method called on a subclass receives that subclass as `cls`. In an `extend` method, `cls` resolves to the effective model class, never the generated helper. The [method override restrictions](models.md#methods-cannot-override-existing-methods) still apply.

```lisp
(type Line
    (let price: decimal 0)

    (@classmethod)
    (fn free (): Line
        (return (cls :price 0)))

    (@staticmethod)
    (fn valid-price (amount: decimal): bool
        (return (>= amount 0)))

    (fn valid (): bool
        (return (cls.valid-price self.price))))

(let line (Line.free))
(print (line.valid))    ; true
```

The factory calls `cls` so a subclass can inherit it and construct its own instances. The validator needs only its argument. In the instance method, `self.price` reads the current line's price and `cls.valid-price` looks up the validator on its class.

The compiler resolves binding before checking the method body.

- Use at most one binding directive per method. Both decorators take no arguments. `(@staticmethod)` has the same meaning as the existing `static` modifier. Combining either decorator with `static` or repeating a binding directive is a compile error.
- Reject binding decorators outside method declarations. Reject references to unavailable implicit receivers, such as `self.price` in a class method. An explicit parameter cannot redeclare an implicit receiver.
- Binding is independent of `async`. Place `(@classmethod)` before `(async fn ...)` for an asynchronous class method. Decorators such as `(@event)` and `(@transaction)` preserve the method's binding and retain their own execution constraints.

## 11. Lambdas

```ebnf
lambda          = "(", "=>", [ parameter-list ],
                  expression, { expression }, ")" ;
```

```lisp
(=> (x: int) (* x 2))
(=> (a: decimal b: decimal) (+ a b))
(=> self.total)
```

Lambdas have no mandatory name. A parameter list is recognized when the initial nested list is empty or its second token is a colon; otherwise the list is a body expression. In the v0.1 baseline, lambda bodies have a synchronous context.

The last-expression result convention for lambda evaluation is presumed by these examples and must be enforced by the runtime.

## 12. Iteration and collections

These forms preserve the provisional v0.1 syntax rather than introduce a different loop dialect.

```ebnf
iteration-binding = "(", identifier, "in", expression, ")" ;

while-expression  = "(", "while", expression,
                    expression, { expression }, ")" ;

for-expression    = "(", "for", iteration-binding,
                    { iteration-binding },
                    expression, { expression }, ")" ;

collect-expression = "(", "collect", iteration-binding,
                     { iteration-binding },
                     [ "(", "when", expression, ")" ],
                     expression, ")" ;
```

### While loop

```lisp
(let i 0)
(while (< i 10)
    (set i (+ i 1)))
```

### Iteration

```lisp
(for (item in items)
    (set total (+ total item.total)))
```

### Collection transformation

```lisp
(let totals
    (collect (item in items)
        (when (> item.total 0))
        item.total))
```

The proposed semantics are iteration over authorized iterable values, optional filtering and collection of result values. A loop must execute within runtime limits. Multiple bindings are recognized by the baseline parser, but the precise nesting/evaluation order is not yet finalized.

### Context managers

Use `with` to run a body under one or more context managers. The first parenthesized group lists the managers. Each expression can be followed by `as` and an assignment target. Whitespace separates managers.

```ebnf
with-expression = "(", [ "async" ], "with", "(", with-item, { with-item }, ")",
                  expression, { expression }, ")" ;
with-item       = expression, [ "as", path ] ;
```

For example, assume the host provides a lock and a report manager. Python's `with open_report() as report:` becomes:

```lisp
(with ((open-report) as report)
    (report.write header)
    (report.write rows))
```

Omit `as` when the body does not need the entry result. Combine managers in the same group to hold the lock until the report closes.

```lisp
(with (lock)
    (refresh-cache))

(with (lock (open-report) as report)
    (report.write rows))
```

Follow [Python's context manager protocol](https://docs.python.org/3/reference/compound_stmts.html#the-with-statement).

1. Evaluate each manager expression once, from left to right. Call `__enter__()` and assign its return value to the optional target before evaluating the next manager. A name bound by `as` remains in the surrounding scope. Existing assignment restrictions apply.
2. Run the body in order. Multiple managers behave like nested `with` forms. Call `__exit__` in reverse order for every manager whose entry succeeded, even if binding a target or entering a later manager fails.
3. On normal completion or early `return`, pass three `null` arguments to `__exit__`. On an exception, pass its type, value and traceback. A truthy exit result suppresses the exception. Otherwise it propagates. Each outer manager sees the outcome after the inner manager exits.

Inside an `async fn`, use `async with` to await `__aenter__()` and `__aexit__()` under the same rules. Plain `with` always uses the synchronous protocol.

```lisp
(async fn fetch-orders ()
    (async with ((open-session) as session)
        (return (await (session.fetch-orders)))))
```

## 13. Member access and resource references

```ebnf
member-path     = identifier, ".", identifier, { ".", identifier } ;
```

```lisp
self.name
self.customer.name
Partner.get
event.next
#res-partner
```

- `.` is the only member-access operator: `obj.member` reads a member of an instance (`self.total`), a type (`Partner.get`) or a context value (`event.next`). Paths chain from left to right: `self.customer.name` is the `name` of `self.customer`.
- `super.member` reads a member of the ancestor, and `(super.method args...)` calls one. `(super)` gives the ancestor object itself. See [Calling the ancestor](classes.md#calling-the-ancestor).
- There are no spaces around `.`; `self . total` is three symbols.
- `->` is not an Orbital operator; `self->total` is a syntax error.
- `#name` denotes a registry reference. It is resolved according to the expected type and namespace of its syntactic context.
- A reference must not be treated as an arbitrary import or filesystem path.
- Access to Python internals or unrestricted reflection must not be inferred from the presence of a member path.

## 14. Definitions and decorators

```ebnf
decorator       = "(", decorator-name, { expression },
                  { named-argument }, ")" ;

decorated-type  = { decorator }, type-definition ;
type-definition = "(", "type", identifier, [ [ "extends" ], path ],
                  { type-member }, ")" ;

decorated-class = { decorator }, class-definition ;
class-definition = "(", "class", identifier, [ [ "extends" ], path ],
                   { type-member }, ")" ;

type-member     = binding | constant | decorated-property | decorated-function ;

decorated-property = { decorator }, property-definition ;

property-definition = "(", "property", identifier, ":", type-expression,
                       accessor, [ accessor ],
                       { named-argument }, ")" ;

accessor        = "(", ( "get" | "set" ), lambda, ")" ;
```

A decorator precedes its target declaration, in source order. Each decorator is registered by the subsystem responsible for its semantics.

### Type

```lisp
(type Money
    (let amount: decimal 0)
    (let currency: string "BRL"))
```

`type` declares a Python dataclass. Its fields are the `let` members that have a type, so instances are compared by value.

### Class

```lisp
(class Cart
    (let total: decimal 0)
    (async fn add (amount: decimal)
        (set self.total (+ self.total amount))))
```

`class` declares a regular Python class, whose instances are compared by identity. It accepts the same members as `type`.

### Inheritance

A type can extend another type, and a class can extend another class. The ancestor follows the name, and the word `extends` is optional:

```lisp
(type Price extends Money
    (let discount: decimal 0))

(class SpecialCart extends Cart
    (let discount: decimal 0))
```

`extends` is a keyword only in this position. A type or class has at most one ancestor.

A method can call the one it replaces with `super`:

```lisp
(class LoggedCart extends Cart
    (async fn add (amount: decimal)
        (print "adding" amount)
        (await (super.add amount))))
```

`super` is reserved: it cannot name a variable, parameter, function or member. It is valid only in non-static methods and property accessors of a `type`, `class` or `model`, including lambdas inside them.

Both forms are valid only at the top level of a program. See [Types and classes](classes.md) for the generated Python and the differences between them.

### Property

```lisp
(property total: decimal
    (get (=> (* self.quantity self.price))))
```

A property has a `get` accessor, a `set` accessor or both, each at most once and wrapping a lambda. It cannot have an initial value. Declare a stored value with `let`, as in `(let quantity: int 1)`.

Decorators such as these can be supplied by the corresponding runtime components:

```lisp
(@transaction)
(fn approve ()
    (set self.state "approved"))

(@event)
(async fn confirm ()
    (set self.state "confirmed"))
```

`approve` uses plain `fn` because `orun.db.transaction.atomic`, used as a decorator, supports only synchronous functions. Around an `async fn`, the transaction would end before the body runs.

The presence of a decorator does not itself implement transactions or events. `@event` without a name is intended to use the method name as its local event identity. The event subsystem is responsible for name resolution and continuation through `event.next`; listener syntax is not included here.

## 15. Orbe ORM model definitions

Model definitions are included here as a fundamental programming construct supplied by the Orbe ORM, not as an administrative resource declaration supplied by an ERP module.

The generic Orbital reader remains independent of the ORM; the ORM registers the semantic handler for `model` and model extension.

A model is declared directly:

```ebnf
model-definition = "(", "model", identifier,
                   { model-member }, ")" ;

model-extension  = "(", "extend", ( identifier | reference ),
                   { model-member }, ")" ;

model-member     = binding | constant | decorated-field
                 | decorated-property | decorated-function ;

decorated-field  = { decorator }, field-definition ;

field-definition = "(", "field", identifier, ":", type-expression,
                   [ expression ], { named-argument }, ")" ;
```

### Fields and properties

`field` declares a field managed by the Orbe ORM. `property` is a language-level property defined by its accessors, and `let` with a type is a plain instance attribute. Neither declares an ORM field. A field can be persisted or computed according to the ORM's registered field schema.

A field requires a name and a type. An optional positional expression specifies its default value. Further named arguments are field metadata; valid keys, argument types and their meaning are determined by the registered ORM field type rather than by the core reader.

```lisp
(field name: string)
(field active: bool true)
(field customer: #res-partner)
(field amount: (decimal 15 2) 0)
```

A registered model reference in the type position allows the ORM to resolve the relationship target. The exact mapping of relation kinds and metadata is part of the ORM type system.

### Model declaration

```lisp
(model res-partner
    (let title "Parceiros")
    (field name: string)
    (field active: bool true))
```

### Model with business operations

```lisp
(model sale-order
    (let title "Pedidos de venda")

    (field number: string)
    (field customer: #res-partner)
    (field total: (decimal 15 2) 0)
    (field state: string "draft")

    (@transaction)
    (fn approve ()
        (set self.state "approved"))

    (async fn requires-approval (): bool
        (return (> self.total 1000))))
```

### Extend an existing model

```lisp
(extend res-partner
    (field credit-limit: decimal 0)

    (async fn has-credit (): bool
        (return (> self.credit-limit 0))))
```

Semantics:

- `model res-partner` defines the model with globally unique canonical identity `res-partner`.
- `#res-partner` refers to that identity.
- `extend res-partner` extends an existing model. The prefix in `extend #res-partner` is optional.
- A dotted model name requires the prefix, as in `(extend #res.partner ...)`. This selects the exact registered name `res.partner`.
- An extension can add class attributes with untyped `let` and `const`, instance attributes with typed `let`, and accessors with `property`. See [attributes and properties](models.md#attributes-and-properties).
- `extend` compiles to a Python helper class with `helper=True`. A method whose Python name already exists on the target or an ancestor causes an `OrbitalCompileError`. See [Orbital models](models.md).
- No separate Python class name is declared by the developer; the compiler may derive one.
- `type` and `class` remain available for non-ORM types; neither is an alternative syntax for declaring a model.
- The former model decorator is removed from the target language grammar.
- ORM fields are declared with `field`, not `property`. Field metadata and defaults are validated by the ORM compiler. Language properties and methods retain their own semantics. Model extensions must resolve to existing registered models and preserve their type and resource constraints.

The ORM extension parses both declarations. The Python compiler supports [extending a registered model](python.md#extending-a-registered-model). It compiles `model` to a regular `orun.db.models.Model` subclass.

### Root-level model rules

At file scope, a `rule` declaration must qualify the rule name with its model name.

```lisp
(rule <model-name>.<rule-name> ...body)
```

```ebnf
root-rule-definition = "(", "rule", qualified-rule-name, rule-body, ")" ;
qualified-rule-name  = identifier, ".", identifier ;
rule-body            = sexpr, { sexpr } ;
```

The qualified name is a single symbol. Its first identifier is the canonical model name and its second is the local rule name. Write the two identifiers together with exactly one dot and no `#` prefix.

```lisp
(rule sale-order.validate-total ...body)  ; valid at file scope
(rule validate-total ...body)             ; missing model name
(rule #sale-order.validate-total ...body) ; invalid reference prefix
```

Here `...body` stands for the rule body. The registered rule handler validates its contents. This qualification requirement applies only at file scope.

## 16. Optional Orbe query grammar

Querying registered models is a programming operation, not a declarative ERP resource. The following is the existing v0.1 query syntax; it is an ORM-provided semantic form, not a requirement for the generic reader.

```ebnf
query           = "(", "join", query-source, { join-clause },
                  "select", expression, { expression },
                  [ "where", expression ],
                  [ "group-by", expression, { expression } ],
                  [ "having", expression ],
                  [ "order-by", ordering, { ordering } ],
                  [ "limit", expression ],
                  [ "offset", expression ], ")" ;

query-source    = reference | "(", "as", reference, identifier, ")" ;

join-clause     = "(", "join", query-source, "on", expression, ")" ;

ordering        = expression, [ "asc" | "desc" ] ;
```

The ORM extends expression handling with the registered `join` form.

```lisp
(join (as #sale-order o)
    (join (as #res-partner p) on (= o.customer p.id))
    select o.number p.name o.total
    where (> o.total 0)
    order-by o.total desc
    limit 100)
```

The keywords `on`, `select`, `where` and subsequent query clauses are not parenthesized separately. Clause order is fixed. Variable-length clauses end at the next clause keyword at the same nesting level. Qualify fields that collide with clause names.

The names and relationship paths in the example are illustrative and must be resolved against the ORM registry. Query compilation must apply access-control and data-isolation rules.

## 17. Semantic validation

The compiler, not the generic reader, should enforce:

- Declaration-context rules and symbol resolution.
- Registered form schemas and callable signatures.
- Type and assignment compatibility.
- Model/resource reference resolution.
- Qualification of root-level rule names and resolution of the model against the ORM registry.
- Context restrictions for `return` and `await`.
- Duplicate names, parameters and keyword arguments.
- Decorator target compatibility.
- Access control, transaction behavior and operation allowlists.

A valid grammar or Python AST is not a security boundary. Only the authorized compiler/runtime is allowed to access the ORM and execute approved operations. Runtime quotas should constrain execution time, recursion, iterations, memory and external operations.

## 18. Compatibility and scope

| Feature | Status |
| --- | --- |
| S-expressions, symbols, literals, references | v0.1 lexical baseline |
| `let`, `set`, `if`, `return`, `fn`, `=>` | v0.1 syntactic baseline |
| `const` | Implemented; checked at compile time only |
| `type`, `class`, `property`, `extend` and fields in `extend` | Implemented; see [Types and classes](classes.md) and [Orbital models](models.md) |
| Direct `model` definitions | Parsed only |
| Root-level `rule` declarations | Qualified names required at file scope |
| Modular semantic definition registry | Architectural direction; implementation required |
| Implicit `cls`, `(@classmethod)` and `(@staticmethod)` | Specified in §10, compiler support pending |
| Static/async functions | Implemented; see [Async functions](async.md) |
| Parameterized types | v0.1 syntax; runtime contracts require validation |
| `isinstance`, `issubclass` | Specified in §9; compiler and runtime support pending; see [Runtime](runtime.md#runtime-type-checks) |
| `for`, `while`, `collect` | Provisional v0.1 syntax |
| Query syntax | v0.1 syntax; ORM compiler required |
| Operator contracts, exact result types, block expressions | Further semantic decisions required |
| Administrative resources | Excluded; separate module-owned specifications |

The baseline refers to parser recognition, not successful ORM integration or verified execution. This is a grammar specification, not a new parser implementation.
