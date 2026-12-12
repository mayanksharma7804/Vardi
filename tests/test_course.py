"""Course labels on lists."""

import pytest

from vardi.lists.course import find_course


@pytest.mark.parametrize("text, label", [
    ("Merit list for AFA courses commencing Jun 2026", "course starting Jun 2026"),
    ("Selection list for courses commencing in January, 2027", "course starting Jan 2027"),
    ("courses commencing 02 Jul 26", "course starting Jul 2026"),
    ("Jul 2026 course merit list", "course starting Jul 2026"),
    ("TGC-145 merit list for 145th course", "course 145"),
    ("Marks of recommended candidates, NDA (I) 2026", None),
    ("", None),
])
def test_find_course(text, label):
    assert find_course(text) == label
