// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2025-10-05

#ifndef PATHTRIE_ITERATOR_H_
#define PATHTRIE_ITERATOR_H_

#include <cstddef>
#include <optional>

#include "pathtrie.h"

namespace pyftpfs {

class PathTrieIterator {
public:
    explicit PathTrieIterator(const PathTrie &trie);

    // Preserves the traversal state when this iterator is moved.
    PathTrieIterator(PathTrieIterator &&) = default;

    // Allows derived iterators to be deleted through a base-class pointer.
    virtual ~PathTrieIterator() = default;

    // Returns a base-class reference to this iterator.
    PathTrieIterator &AsIterator();

    // Returns the next path if one remains, or an empty result otherwise.
    std::optional<std::string> Next();

    // Puts the path back so the iterator can yield it on the next call.
    void RestorePendingPath(std::string path) noexcept;

protected:
    const PathTrie &trie_;

    // Keeps the child range and path length needed to resume traversal at a node.
    struct Frame {
        TrieChildren::const_iterator next_child;
        TrieChildren::const_iterator end;
        std::size_t prefix_length;
    };
    std::vector<Frame> stack_;

    // Records the trie version when this iterator was created.
    const std::uint64_t expected_mutation_version_;

    // Holds the path assembled during traversal.
    std::string current_path_;

    // Each traversal order implements how the next path is selected.
    virtual std::optional<std::string> NextPath() = 0;

    // Throws if the trie changed after this iterator was created.
    void EnsureIteratorValid() const;

    // Adds a node's child range and path length to the traversal stack.
    void PushFrame(const TrieNode *node, std::size_t prefix_length);

    // Appends a segment to the current path, adding a separator when needed.
    void AppendPathSegment(std::string_view segment);

private:
    // Keeps the iterator exhausted even if the trie changes later.
    bool exhausted_{false};

    // Keeps the path if conversion to a string fails.
    std::optional<std::string> pending_path_;
};

} // namespace pyftpfs

#endif
