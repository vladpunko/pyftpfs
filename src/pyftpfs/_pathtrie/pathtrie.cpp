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
    // Moving children to the work stack before destroying their parent prevents
    // recursive cleanup and stack overflow on very deep paths.
    std::vector<std::unique_ptr<TrieNode>> pending;
    if (root) {
        pending.push_back(std::move(root));
    }

    while (!pending.empty()) {
        // Move ownership of the node to `current` before processing its children.
        auto current = std::move(pending.back());
        pending.pop_back();  // safely remove the moved-from entry from the work stack

        // Transfer each child to the work stack.
        for (auto &entry : current->children) {
            pending.push_back(std::move(entry.second));
        }

        current->children.clear();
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
    TrieNode *child_ptr = child.get();
    // Store the new child under its segment and transfer ownership to the map.
    node->children.emplace(std::string(segment), std::move(child));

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
    const bool isAbsolute = path.front() == kPathSeparator.front();
    TrieNode *node = root_.get();
    if (isAbsolute) {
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

    // Collect the iterator's paths into the result vector.
    PathTrieIteratorPreOrder iterator(*this);
    while (auto path = iterator.Next()) {
        paths.push_back(std::move(*path));
    }

    return paths;
}

} // namespace pyftpfs
