# Why Orbital exists

Orbital gives the ERP and AI agents a shared way to work with business specifications. A developer should be able to express a rule once, the ERP should be able to enforce it, and an agent should be able to inspect it, explain it and propose a change to the same definition.

## The problem

Consider a user asking, “Why can't I delete this receivable?” The data dictionary can identify the settlement fields. A tutorial can show where to find the delete action. Neither tells us which condition blocked this operation.

When that condition is buried in a method, an agent has to reconstruct it from control flow, event handlers and module overrides. Copying the condition into a separate support document creates a second version that can drift as the code changes.

The design goal is to make the executable part of the specification available as structured data. Prose still matters for the business rationale, terminology and procedures that a condition alone cannot convey.

## One rule, two uses

Suppose a finance module prevents deletion whenever a receivable has a positive settled amount. The table illustrates the information a consumer would need. It defines no new Orbital syntax.

| Property | Example |
| --- | --- |
| Rule identifier | `finance.receivable.prevent-settled-deletion` |
| Target | Receivable |
| Trigger | Before deletion |
| Condition | Settled amount is greater than zero |
| Effect | Reject deletion |
| Guidance | Reverse the settlement before deleting the receivable. |

**The ERP** evaluates the condition against the record and enforces the result. A partial settlement is enough to block deletion. A zero balance in the settled amount clears this rule alone. Other rules may still block the operation.

**The agent** can explain why partial settlements count by inspecting the comparison. To say why a particular deletion failed, it also needs authorized evidence, such as a rejection carrying the rule identifier. Without that evidence it should describe the applicable restriction and say what remains to be checked.

If the policy changes, the agent can propose an edit to the condition and tests for unpaid, partially settled and fully settled receivables. The proposal goes through the same validation and review as a developer's change.

## How the representation works

The [core grammar](../orbital-grammar.md) separates reading, semantic analysis and execution. Each stage answers a different question.

1. **Reader.** Lisp-style S-expressions give the source a regular tree structure. Tools can locate and edit a condition as a subtree while preserving the surrounding definition.
2. **Semantic compiler.** The compiler resolves names, types, references and forms registered by modules. This gives the expressions their meaning in a particular installation. For example, the administration module can define what a menu item means without teaching the reader about menus.
3. **Runtime.** The ERP evaluates authorized operations through framework services. Inspecting a definition grants no permission to execute it or access the records it refers to.

The key design choice is to expose the resolved meaning to tools. Parentheses alone cannot tell an agent which field a symbol refers to or which customization is active.

## What an agent should be able to query

A semantic query interface is a design goal. Given the installed module versions and active customizations, it should let an agent find the rules for a model and event, trace each rule to its source, and identify the fields it reads or changes where those dependencies can be determined. Dynamic behavior should be marked as unknown when static analysis cannot resolve it.

Use these queries for exact questions such as “Which rules run before deletion?” Use document retrieval for questions such as “How do I reverse a settlement?” Both should respect the installation and the user's access rights.

## How to judge success

Change a rule in one module and test two installations, one with the module enabled and one without it. Check that the ERP enforces the expected behavior in each installation, that the agent cites the applicable definition, and that it distinguishes a possible cause from a confirmed rejection. If a separate description of the condition must be edited by hand to keep the answer correct, the shared representation has fallen short.
