// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2025-10-05

#include <string_view>
#include <utility>
#include <vector>

#include "pathtrie.h"
#include "pathtrie_iterator_preorder.h"

namespace pyftpfs {

PathTrie::PathTrie() : root_(std::make_unique<TrieNode>()) {}

PathTrie::~PathTrie()
{
    DestroyTrieNodesIteratively(root_);
}

void
PathTrie::DestroyTrieNodesIteratively(std::unique_ptr<TrieNode> &root)
{
    TrieNode *current = root.get();
    // Delete leaves and continue upward through their parent links.
    while (current != nullptr) {
        if (!current->children.empty()) {
            // Descend until the node is a leaf to avoid recursive destruction.
            current = current->children.begin()->second.get();

            continue;
        }

        // The root has no parent entry, so destroy it to finish cleanup.
        if (current == root.get()) {
            root.reset();
            current = nullptr;

            continue;
        }

        // Remove the leaf from its parent, then continue cleanup at the parent.
        TrieNode *parent = current->parent;
        TrieChildren::iterator parent_entry = current->parent_entry;
        parent->children.erase(parent_entry);
        current = parent;
    }
}

void
PathTrie::Clear()
{
    // Prepare the replacement first so allocation failure leaves the trie intact.
    auto new_root = std::make_unique<TrieNode>();

    // Invalidate iterators before releasing the nodes they reference.
    ++mutation_version_;
    DestroyTrieNodesIteratively(root_);

    root_ = std::move(new_root);
}

TrieNode *
PathTrie::FindOrCreateChild(TrieNode *node, std::string_view segment)
{
    // Return the existing child when the segment is already present.
    auto existing = node->children.find(segment);
    if (existing != node->children.end()) {
        return existing->second.get();
    }

    auto child = std::make_unique<TrieNode>();
    // Store the new child under its segment and transfer ownership to the map.
    auto child_entry =
        node->children.emplace(std::string(segment), std::move(child)).first;

    // Save the parent and map entry so cleanup can remove this child.
    TrieNode *child_ptr = child_entry->second.get();
    child_ptr->parent = node;
    child_ptr->parent_entry = child_entry;

    return child_ptr;
}

void
PathTrie::Insert(const std::string &path)
{
    if (path.empty()) {
        return;
    }

    // A non-empty insert invalidates iterators, even when the path already exists.
    ++mutation_version_;

    // Absolute paths enter the root segment before processing other segments.
    const bool is_absolute = path.front() == kPathSeparator.front();
    TrieNode *node = root_.get();
    if (is_absolute) {
        node = FindOrCreateChild(node, kPathSeparator);
    }

    // Add the path to the trie one segment at a time.
    const std::string_view path_view(path);
    std::size_t start = 0;
    while (start < path_view.size()) {
        // Find where the current segment ends.
        std::size_t end = path_view.find(kPathSeparator.front(), start);
        if (end == std::string_view::npos) {
            end = path_view.size();
        }

        const std::string_view segment = path_view.substr(start, end - start);
        // Skip empty segments and ignore `.` and `..` as a safeguard.
        if (!segment.empty() && segment != "." && segment != "..") {
            node = FindOrCreateChild(node, segment);
        }

        start = end + 1;
    }
}

std::vector<std::string>
PathTrie::GetAllUniquePaths() const
{
    std::vector<std::string> paths;

    // Move each returned path into the result vector instead of copying it.
    PathTrieIteratorPreOrder iterator(*this);
    while (auto path = iterator.Next()) {
        paths.push_back(std::move(*path));
    }

    return paths;
}

} // namespace pyftpfs
