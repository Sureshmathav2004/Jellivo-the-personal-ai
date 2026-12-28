"""What a Mac tells screen readers about the apps: names, places and kinds of controls."""

from __future__ import annotations

import objc
from ApplicationServices import (AXUIElementCopyActionNames, AXUIElementCopyAttributeValue, AXUIElementCopyElementAtPosition, AXUIElementCopyMultipleAttributeValues, AXUIElementCreateApplication,
                                 AXUIElementCreateSystemWide, AXUIElementPerformAction, AXUIElementSetAttributeValue, AXUIElementSetMessagingTimeout, AXValueCreate, AXValueGetValue)

POINT, SIZE, RANGE = 1, 2, 4
NO_ANSWER = -25204  # the app is busy or stuck
ANSWER_SECONDS = 1.5
ATTRIBUTES = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXEnabled", "AXPosition", "AXSize", "AXChildren", "AXPlaceholderValue"]
# By the names that Windows has for them, because everything else goes by those.
KINDS = {"AXButton": "Button", "AXMenuButton": "Button", "AXDisclosureTriangle": "Button", "AXCheckBox": "CheckBox", "AXSwitch": "CheckBox", "AXRadioButton": "RadioButton", "AXPopUpButton": "ComboBox",
         "AXComboBox": "ComboBox", "AXTextField": "Edit", "AXTextArea": "Edit", "AXSearchField": "Edit", "AXLink": "Hyperlink", "AXMenuItem": "MenuItem", "AXMenuBarItem": "MenuItem", "AXSlider": "Slider",
         "AXIncrementor": "Spinner", "AXRow": "ListItem", "AXCell": "DataItem", "AXStaticText": "Text", "AXImage": "Image", "AXGroup": "Group", "AXWebArea": "Document", "AXHeading": "Heading",
         "AXColorWell": "Button", "AXDockItem": "Button"}
BY_SUBROLE = {"AXTabButton": "TabItem", "AXOutlineRow": "TreeItem", "AXSwitch": "CheckBox", "AXToggle": "CheckBox"}
WINDOW_BUTTONS = {"AXCloseButton": "Close", "AXMinimizeButton": "Minimise", "AXZoomButton": "Zoom", "AXFullScreenButton": "Full screen"}
# What a web page calls them.
ROLES = {"AXRow": "row", "AXCell": "gridcell", "AXList": "list", "AXTable": "table", "AXLandmarkBanner": "banner", "AXLandmarkMain": "main", "AXLandmarkNavigation": "navigation",
         "AXLandmarkComplementary": "complementary", "AXTabButton": "tab", "AXApplicationDialog": "dialog"}
ALL = AXUIElementCreateSystemWide()
AXUIElementSetMessagingTimeout(ALL, ANSWER_SECONDS)  # for every app: one that is stuck would hold everything up
_own = {}
objc.loadBundleFunctions(objc.loadBundle("ApplicationServices", {}, bundle_path="/System/Library/Frameworks/ApplicationServices.framework"), _own,
                         [("_AXUIElementGetWindow", b"i^{__AXUIElement=}o^I")])


def get(item, name: str):
    try:
        failed, value = AXUIElementCopyAttributeValue(item, name, None)
    except (TypeError, ValueError):
        return None
    return None if failed else value


def put(item, name: str, value) -> bool:
    return AXUIElementSetAttributeValue(item, name, value) == 0


def do(item, action: str) -> bool:
    """An app that opens a menu or a question answers late, though it has done it."""
    return AXUIElementPerformAction(item, action) in (0, NO_ANSWER)


def can(item, action: str) -> bool:
    failed, actions = AXUIElementCopyActionNames(item, None)
    return not failed and action in (actions or ())


def window_id(window) -> int:
    failed, number = _own["_AXUIElementGetWindow"](window, None)
    return 0 if failed else number


def app(pid: int):
    return AXUIElementCreateApplication(pid)


def at(x: float, y: float):
    failed, item = AXUIElementCopyElementAtPosition(ALL, x, y, None)
    return None if failed else item


def place(point, size) -> tuple[int, int, int, int]:
    """Left, top, right, bottom."""
    try:
        _, p = AXValueGetValue(point, POINT, None)
        _, s = AXValueGetValue(size, SIZE, None)
        return round(p.x), round(p.y), round(p.x + s.width), round(p.y + s.height)
    except (TypeError, ValueError, AttributeError):
        return 0, 0, 0, 0


def box(item) -> tuple[int, int, int, int]:
    return place(get(item, "AXPosition"), get(item, "AXSize"))


def move(item, box: tuple[int, int, int, int]) -> None:
    left, top, right, bottom = box
    put(item, "AXSize", AXValueCreate(SIZE, (right - left, bottom - top)))
    put(item, "AXPosition", AXValueCreate(POINT, (left, top)))
    put(item, "AXSize", AXValueCreate(SIZE, (right - left, bottom - top)))  # once more: before the move there may not have been room for it


def chosen(item) -> tuple[int, int] | None:
    """What is marked in a text: where it begins and how long it is."""
    value = get(item, "AXSelectedTextRange")
    if value is None:
        return None
    there, found = AXValueGetValue(value, RANGE, None)
    return (found.location, found.length) if there and hasattr(found, "location") else tuple(found) if there else None


def choose(item, start: int, length: int) -> bool:
    return put(item, "AXSelectedTextRange", AXValueCreate(RANGE, (start, length)))


class Seen:
    """One look at a control, with all that is asked of it at once."""

    __slots__ = ("item", "role", "sub", "title", "says", "value", "enabled", "box", "children", "hint")

    def __init__(self, item):
        self.item = item
        failed, found = AXUIElementCopyMultipleAttributeValues(item, ATTRIBUTES, 0, None)
        role, sub, title, says, value, enabled, point, size, children, hint = found if not failed and found and len(found) == len(ATTRIBUTES) else [None] * len(ATTRIBUTES)
        text = lambda v: str(v) if isinstance(v, str) else ""
        self.role, self.sub, self.title, self.says, self.hint = map(text, (role, sub, title, says, hint))
        self.value = value if isinstance(value, (str, int, float)) else None
        self.enabled = enabled is not False and enabled != 0  # what doesn't say is usable
        self.box = place(point, size)
        self.children = list(children) if hasattr(children, "__len__") and not isinstance(children, str) else []

    @property
    def kind(self) -> str:
        return BY_SUBROLE.get(self.sub) or KINDS.get(self.role, "")

    @property
    def name(self) -> str:
        """What is written on it. Empty if it doesn't say."""
        if self.role == "AXStaticText":
            return str(self.value or self.title or self.says)
        return self.title or self.says or WINDOW_BUTTONS.get(self.sub) or self.hint or ""

    def words(self, most: int = 60, deep: int = 5) -> str:
        """The words inside it, for a row or a button that has no name of its own."""
        found, stack = [], [(child, 1) for child in reversed(self.children)]
        while stack and len(found) < 6 and most > 0:
            child, level = stack.pop()
            most -= 1
            inside = Seen(child)
            if inside.role in ("AXStaticText", "AXTextField", "AXHeading") and (said := str(inside.value or "") or inside.name):
                found.append(said)
            elif inside.role == "AXImage" and inside.name:
                found.append(inside.name)
            elif level < deep:
                stack += [(c, level + 1) for c in reversed(inside.children)]
        return ", ".join(found)
