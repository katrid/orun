# Orbital — Runtime

**Framework:** Orbe  
**Implementation:** `orun/orbital/runtime.py`  
**Status:** The runtime namespace is implemented. The type-check builtins described below are specified; their compiler and runtime implementation is pending.

The runtime provides the execution environment for compiled Orbital code. The compiler translates Orbital to Python AST, but Orbital code does not receive unrestricted access to Python builtins.

## Execution namespace

`orun.orbital.runtime.namespace(**names)` creates the globals used for evaluation, with explicitly supplied application names, registered Orbital builtins and compiler helpers. The runtime binds these functions using reserved internal names (for example, `__orbital_round__`).

A builtin must have both a compiler signature in `BUILTIN_FUNCTIONS` and a runtime implementation in `BUILTINS`. The runtime checks that these registries contain matching names. Adding a builtin does not require a new reader form or exposing Python's full builtin namespace.

The restricted namespace is one part of the execution boundary, not a complete security sandbox by itself. The compiler and host must also enforce the authorization of names, references, operations and execution limits.

## Runtime type checks

Orbital defines two builtin functions for testing the relationship between objects and classes. Both have semantics corresponding to the Python functions of the same name and return a Boolean (`bool`).

| Function | Arguments | Result |
| --- | --- | --- |
| `isinstance` | Object, class | Whether the object is an instance of the class or one of its subclasses |
| `issubclass` | Class, class | Whether the first class is the second class or inherits from it |

### Checking an instance

```lisp
(class Customer
    (let name: string ""))

(class SpecialCustomer extends Customer
    (let discount: decimal 0))

(let customer (SpecialCustomer))

(isinstance customer Customer)        ; true
(isinstance customer SpecialCustomer) ; true
(isinstance (Customer) SpecialCustomer) ; false
(isinstance null Customer)            ; false
```

A class test includes inheritance; it is not a comparison of exact runtime class identity. Classes declared with either `class` or `type`, and authorized Python classes made available to Orbital, can be used.

The Python equivalent of `(isinstance customer Customer)` is:

```python
isinstance(customer, Customer)
```

### Checking inheritance

```lisp
(issubclass SpecialCustomer Customer) ; true
(issubclass Customer SpecialCustomer) ; false
(issubclass Customer Customer)        ; true
```

The Python equivalent of `(issubclass SpecialCustomer Customer)` is:

```python
issubclass(SpecialCustomer, Customer)
```

A class is considered a subclass of itself. Inheritance relationships are transitive.

### Checking ORM models

A model registry reference may resolve to an ORM model class:

```lisp
(isinstance partner #res-partner)
(issubclass #res-partner #res-partner)
```

The compiler and ORM reference resolver must resolve `#res-partner` to the authorized registered model class, not to its model name, queryset or record identifier. The test operates on the object or class already supplied; it does not fetch records or grant model permissions.

### Validation and errors

- Both builtins take exactly two positional arguments; named arguments are not supported.
- The second argument of either function must resolve to an authorized class object. The first argument of `issubclass` must also resolve to a class object.
- Class operands may use a class name, an authorized qualified path, a class-valued expression or a model reference that resolves to a class.
- An invalid class operand must raise a compile-time error when statically detectable or a runtime error (such as `TypeError`) otherwise. A valid negative relationship returns `false`.
- Class names supplied as strings, parameterized type expressions, tuples and unions of classes are outside this contract. Only a single class object is accepted per class argument.
- `typeof` is a separate type-inspection operation described in [Grammar](grammar.md#runtime-type-inspection); its exact result representation has not been finalized. Neither type-check function depends on it.

### Compiler and runtime integration

The planned implementation must:

1. Register `isinstance` and `issubclass` with exact arity `(2, 2)` in `BUILTIN_FUNCTIONS`.
2. Register corresponding authorized implementations in the runtime's `BUILTINS` registry. Validate class operands and apply Python instance/subclass semantics only to classes permitted by the execution context.
3. Compile calls to their reserved runtime function names via the existing builtin-call mechanism; do not expose unrestricted Python builtin access.
4. Resolve model references through the authorized ORM resolver, preserving existing access controls. Do not enable arbitrary imports or class-name lookup as a side effect of a type check.

The compiler should reject incorrect arity and named arguments through the existing builtin validation path. Tests should cover direct instances, inheritance, unrelated classes, class identity in `issubclass`, ORM references, invalid class operands and incorrect calls.

See [Grammar](grammar.md#runtime-type-inspection), [Types and classes](classes.md), and [Models](models.md).
