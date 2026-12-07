// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2026-03-03

#include <optional>
#include <string>

#include "pathtrie_iterator_preorder.h"

namespace pyftpfs {

PathTrieIteratorPreOrder::PathTrieIteratorPreOrder(const PathTrie &trie)
    : PathTrieIterator(trie)
{}

std::optional<std::string>
PathTrieIteratorPreOrder::NextPath()
{
    while (!stack_.empty()) {
        Frame &frame = stack_.back();
        if (frame.next_child == frame.end) {
            // Restore the parent path after visiting all of this node's children.
            current_path_.resize(frame.prefix_length);
            stack_.pop_back();

            continue;
        }

        // Advance the parent iterator before descending into the next child.
        const auto child_entry = frame.next_child++;

        // Save the current prefix so it can be restored after visiting this subtree.
        const std::size_t prefix_length = current_path_.size();

        // Return a copy now so the next call can reuse the buffer while visiting
        // descendants.
        AppendPathSegment(child_entry->first);
        PushFrame(child_entry->second.get(), prefix_length);

        return current_path_;
    }

    // No frames remain, so there are no more paths to return.
    return std::nullopt;
}

} // namespace pyftpfs
