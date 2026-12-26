from __future__ import annotations

from typing import TypeVar, Type, Any, Optional, Dict, Tuple

from enum import Enum

__all__ = ('plural', 'try_enum', 'check_dict_format', 'safe_str')

E = TypeVar('E', bound='Enum')

class plural:
    def __init__(self, value: int):
        self.value: int = value

    def __format__(self, format_spec: str) -> str:
        v = self.value
        singular, sep, _plural = format_spec.partition('|')
        _plural = _plural or f'{singular}s'
        if abs(v) != 1:
            return f'{v} {_plural}'
        return f'{v} {singular}'
    

def try_enum(cls: Type[E], val: Any) -> Optional[E]:
    """A function that tries to turn the value into enum ``cls``.

    If it fails it returns None.
    """

    try:
        return cls._enum_value_map_[val]  # type: ignore 
    except (KeyError, TypeError, AttributeError):
        return None


def check_dict_format(d: Dict[Any, Any], *, check_keys: Dict[str, Type]) -> None:
    """Check if the dictionary is formatted correctly.

    Args:
        d (Dict[Any, Any]): The dictionary to check.

    Raises:
        ValueError: If the dictionary is not formatted correctly.
    """
    key_not_found = lambda k: KeyError(f"Key `{k}` not found in the dictionary.")
    wrong_type = lambda k, type_: TypeError(f"Key `{k}` is not of type `{type_}`.")

    for k, v in check_keys.items():
        if k not in d:
            raise key_not_found(k)
        
        if not isinstance(d[k], v):
            raise wrong_type(k, v)
        

def safe_str(string: str, *, max_length: int=2024) -> str:
    if string is None:
        return ''
    
    if len(string) < max_length:
        return string
    
    return string[:max_length - 1] + '…'
