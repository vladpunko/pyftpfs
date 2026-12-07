# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2025-10-05

__all__: list[str] = [
    "PathTrieIterator",
    "PathTrieIteratorPreOrder",
    "PathTrieIteratorPostOrder",
    "PathTrie",
]

class PathTrieIterator:
    def __iter__(self) -> "PathTrieIterator":
        """Returns self as an iterator."""
        ...

    def __next__(self) -> str:
        """Returns the next unique path string."""
        ...

class PathTrieIteratorPreOrder(PathTrieIterator): ...
class PathTrieIteratorPostOrder(PathTrieIterator): ...

class PathTrie:
    def __init__(self) -> None: ...
    def __iter__(self) -> PathTrieIteratorPreOrder:
        """Returns an iterator over all unique paths.

        Mutating the trie invalidates the iterator."""
        ...

    def __reversed__(self) -> PathTrieIteratorPostOrder:
        """Returns an iterator over all unique paths in post-order.

        Mutating the trie invalidates the iterator."""
        ...

    def clear(self) -> None:
        """Clears the entire trie."""
        ...

    def insert(self, path: str) -> None:
        """Inserts a path that has already been normalized by the caller."""
        ...

    def get_all_unique_paths(self) -> list[str]:
        """Returns all unique paths as a list of strings."""
        ...
