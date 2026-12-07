// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2026-03-03

#ifndef PATHTRIE_ITERATOR_PREORDER_H_
#define PATHTRIE_ITERATOR_PREORDER_H_

#include "pathtrie_iterator.h"

namespace pyftpfs {

// Traverses each trie path before its descendants.
class PathTrieIteratorPreOrder : public PathTrieIterator {
public:
    // Creates a preorder iterator for the given trie.
    explicit PathTrieIteratorPreOrder(const PathTrie &trie);

    // Returns the next path in preorder.
    std::optional<std::string> NextPath() override;
};

} // namespace pyftpfs

#endif
