import sys

# Python 3.9's dataclass decorator does not accept the slots keyword at all.
DATACLASS_SLOTS = {"slots": True} if sys.version_info >= (3, 10) else {}
