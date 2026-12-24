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
reference       = "#", identifier ;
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
- The current lexer accepts simple model reference names, not dotted or namespace-qualified references.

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
(fn add (a: int b: int): int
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
declaration     = decorated-function | decorated-type
                | model-definition | model-extension
                | root-rule-definition ;

expression      = literal | path | reference
                | binding | assignment | conditional | return-expression
                | lambda | await-expression | while-expression
                | for-expression | collect-expression | call ;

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

`let` introduces a binding; `set` updates an existing assignable target. Assignments must preserve the target type and respect scope, model mutability and authorization. At type or model level, `let` describes a class member.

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
```

`typeof` accepts one expression. Its exact runtime result representation depends on the type system.

## 10. Functions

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
(fn calculate-total (quantity: int price: decimal): decimal
    (return (* quantity price)))
```

### Function invocation

```lisp
(calculate-total 10 25.50)
```

### Default parameters

```lisp
(fn calculate-discount (total: decimal rate: decimal = 0.10): decimal
    (return (* total rate)))
```

### Static and asynchronous functions

```lisp
(static fn validate (value: decimal): bool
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

The baseline parser recognizes defaults, static and asynchronous modifiers, but these runtime contracts still require compiler support.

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
type-definition = "(", "type", identifier, { type-member }, ")" ;

type-member     = binding | decorated-property | decorated-function ;

decorated-property = { decorator }, property-definition ;

property-definition = "(", "property", identifier, ":", type-expression,
                       [ property-initialization ],
                       { named-argument }, ")" ;

property-initialization = expression | accessor, [ accessor ] ;
accessor        = "(", ( "get" | "set" ), lambda, ")" ;
```

A decorator precedes its target declaration, in source order. Each decorator is registered by the subsystem responsible for its semantics.

```lisp
(type Money
    (property amount: decimal 0)
    (property currency: string "BRL"))
```

### Computed property

```lisp
(property total: decimal
    (get (=> (* self.quantity self.price))))
```

A property may have an initializer or accessors, not both. Accessor kinds must be unique. In a property initializer position, `(get ...)` and `(set ...)` denote accessor declarations and must wrap a lambda.

Decorators such as these can be supplied by the corresponding runtime components:

```lisp
(@transaction)
(fn approve ()
    (set self.state "approved"))

(@event)
(fn confirm ()
    (set self.state "confirmed"))
```

The presence of a decorator does not itself implement transactions or events. `@event` without a name is intended to use the method name as its local event identity. The event subsystem is responsible for name resolution and continuation through `event.next`; listener syntax is not included here.

## 15. Orbe ORM model definitions

Model definitions are included here as a fundamental programming construct supplied by the Orbe ORM, not as an administrative resource declaration supplied by an ERP module.

The generic Orbital reader remains independent of the ORM; the ORM registers the semantic handler for `model` and model extension.

A model is declared directly:

```ebnf
model-definition = "(", "model", identifier,
                   { model-member }, ")" ;

model-extension  = "(", "extend", reference,
                   { model-member }, ")" ;

model-member     = binding | decorated-field
                 | decorated-property | decorated-function ;

decorated-field  = { decorator }, field-definition ;

field-definition = "(", "field", identifier, ":", type-expression,
                   [ expression ], { named-argument }, ")" ;
```

### Fields and properties

`field` declares a field managed by the Orbe ORM. `property` remains a language-level instance property, including computed properties defined through accessors, and does not itself declare an ORM field. A field can be persisted or computed according to the ORM's registered field schema.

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

    (fn requires-approval (): bool
        (return (> self.total 1000))))
```

### Extend an existing model

```lisp
(extend #res-partner
    (field credit-limit: decimal 0)

    (fn has-credit (): bool
        (return (> self.credit-limit 0))))
```

Semantics:

- `model res-partner` defines the model with globally unique canonical identity `res-partner`.
- `#res-partner` refers to that identity.
- `extend #res-partner` extends an existing model.
- No separate Python class name is declared by the developer; the compiler may derive one.
- `type` remains available for non-ORM types; it is not an alternative syntax for declaring a model.
- The former model decorator is removed from the target language grammar.
- ORM fields are declared with `field`, not `property`. Field metadata and defaults are validated by the ORM compiler. Language properties and methods retain their own semantics. Model extensions must resolve to existing registered models and preserve their type and resource constraints.

The direct `model` declaration is the newly adopted architectural syntax. The original v0.1 parser does not yet implement it as a dedicated declaration form.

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
| `type`, `property`, `extend` | v0.1 syntactic baseline |
| Direct `model` and ORM `field` definitions | Newly adopted; compiler support required |
| Root-level `rule` declarations | Qualified names required at file scope |
| Modular semantic definition registry | Architectural direction; implementation required |
| Static/async functions and parameterized types | v0.1 syntax; runtime contracts require validation |
| `for`, `while`, `collect` | Provisional v0.1 syntax |
| Query syntax | v0.1 syntax; ORM compiler required |
| Operator contracts, exact result types, block expressions | Further semantic decisions required |
| Administrative resources | Excluded; separate module-owned specifications |

The baseline refers to parser recognition, not successful ORM integration or verified execution. This is a grammar specification, not a new parser implementation.
