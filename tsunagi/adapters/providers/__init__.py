from ..addon_actions import Registry
from . import fsrs_helper

fsrs_helper.provide(Registry(bundled=True))
