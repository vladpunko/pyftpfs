// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2025-10-05

#include <stdexcept>

#include "pathtrie_iterator.h"

namespace pyftpfs {

PathTrieIterator::PathTrieIterator(const PathTrie &trie)
    : trie_(trie), expected_mutation_version_(trie.mutation_version_)
{
    if (!trie_.root_->children.empty()) {
        // Start traversal at the trie root with an empty path prefix.
        PushFrame(trie_.root_.get(), 0);
    }
}

PathTrieIterator &
PathTrieIterator::AsIterator()
{
    return *this;
}

std::optional<std::string>
PathTrieIterator::Next()
{
    // Keep an exhausted iterator exhausted even if the trie changes later.
    if (exhausted_) {
        return std::nullopt;
    }

    // Throw if the trie changed since this iterator was created.
    EnsureIteratorValid();

    // Retry the saved path before advancing the traversal again.
    if (pending_path_) {
        auto path = std::move(pending_path_);
        // Clear the slot so the path is returned only once.
        pending_path_.reset();

        return path;
    }

    try {
        auto path = NextPath();
        exhausted_ = !path;

        return path;
    } catch (...) {
        // Path or stack growth can throw after advancing the traversal state.
        // Exhaust the iterator to prevent resuming from an inconsistent state.
        exhausted_ = true;

        throw;
    }
}

void
PathTrieIterator::RestorePendingPath(std::string path) noexcept
{
    pending_path_ = std::move(path);
}

void
PathTrieIterator::EnsureIteratorValid() const
{
    if (trie_.mutation_version_ != expected_mutation_version_) {
        throw std::runtime_error("The trie was modified during iteration.");
    }
}

void
PathTrieIterator::PushFrame(const TrieNode *node, std::size_t prefix_length)
{
    stack_.push_back(
        {node->children.begin(), node->children.end(), prefix_length}
    );
}

void
PathTrieIterator::AppendPathSegment(std::string_view segment)
{
    // Add a separator only when the current path does not already end with one.
    if (!current_path_.empty() && current_path_.back() != kPathSeparator.front()) {
        current_path_.push_back(kPathSeparator.front());
    }

    current_path_.append(segment);
}

} // namespace pyftpfs
