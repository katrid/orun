# Orbital menu items

Install the [Orbital extension](../../../../docs/orbital/extensions.md) with the repository
root and `addons` on the Python path.

```python
from orun.orbital.parser import default_registry, parse

registry = default_registry(['erp.admin'])
source = """
(menuitem contacts "Contacts" :sequence 91 :icon "/static/contacts/contacts.svg"
    (menuitem partners "Partners"
        (menuitem people "Contacts" :action #view-partner)))
(menuitem countries :parent #contacts :action #view-countries)
"""
contacts, countries = parse(source, 'menus.orb', registry=registry).body
assert contacts.children[0].children[0].option('action').name == 'view-partner'
```

Use `(menuitem id [label] [:key value ...] [member ...])` at the top level or
inside another menu item. Put options before children. Supply the label as an
expression or with `:name`. An action lets you omit the label, leaving it for
the resource loader to derive from the action name.

Use identifiers for new IDs and `#references` for `:parent` and `:action`.
Quote existing dotted IDs to preserve them exactly.

```lisp
(menuitem "menu.contacts.partners.partner" :name "Contacts"
    :parent "menu.contacts.partners" :action "action.contacts.view.partner")
```

Parsing returns `MenuItem` syntax nodes. It leaves references unresolved and
writes no database records. Other extensions can register additional forms in
the `menuitem` body. `members` preserves all forms in source order and
`children` selects just the nested menu items.
