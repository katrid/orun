"""Test extension that requires sample_extension and adds a member to its ``menu`` body."""
from orun.orbital.parser import Extension, FormKind, Literal

extension = Extension('test_orbital.dependent_extension', requires=['test_orbital.sample_extension'])


@extension.form('separator', kind=FormKind.MEMBER, bodies=['menu'])
def separator(parser, form, ctx, decorators):
    return Literal('string', '---', '"---"', span=form.span)
