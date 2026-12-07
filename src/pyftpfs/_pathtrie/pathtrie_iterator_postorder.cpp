// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2026-03-03

#include <optional>
#include <string>

#include "pathtrie_iterator_postorder.h"

namespace pyftpfs {

PathTrieIteratorPostOrder::PathTrieIteratorPostOrder(const PathTrie &trie)
    : PathTrieIterator(trie)
{}

std::optional<std::string>
PathTrieIteratorPostOrder::NextPath()
{
    while (!stack_.empty()) {
        Frame &frame = stack_.back();
        if (frame.next_child == frame.end) {
            if (current_path_.empty()) {
                // The root frame represents the trie, not a path.
                stack_.pop_back();

                continue;
            }

            // Copy the path after visiting its children and before restoring the
            // parent prefix for the next call.
            std::string path = current_path_;
            current_path_.resize(frame.prefix_length);
            stack_.pop_back();

            return path;
        }

        // Advance the parent before descending into its next child.
        const auto child_entry = frame.next_child++;

        // Save the parent path length to restore it after the child subtree.
        const std::size_t prefix_length = current_path_.size();

        // Visit the child's descendants before returning its path.
        AppendPathSegment(child_entry->first);
        PushFrame(child_entry->second.get(), prefix_length);
    }

    // No frames remain, so there are no more paths to return.
    return std::nullopt;
}

} // namespace pyftpfs
