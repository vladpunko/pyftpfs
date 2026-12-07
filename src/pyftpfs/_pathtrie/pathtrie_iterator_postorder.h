// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2026-03-03

#ifndef PATHTRIE_ITERATOR_POSTORDER_H_
#define PATHTRIE_ITERATOR_POSTORDER_H_

#include "pathtrie_iterator.h"

namespace pyftpfs {

// Traverses each trie path after its descendants.
class PathTrieIteratorPostOrder : public PathTrieIterator {
public:
    // Creates a postorder iterator for the given trie.
    explicit PathTrieIteratorPostOrder(const PathTrie &trie);

    // Returns the next path in postorder.
    std::optional<std::string> NextPath() override;
};

} // namespace pyftpfs

#endif
