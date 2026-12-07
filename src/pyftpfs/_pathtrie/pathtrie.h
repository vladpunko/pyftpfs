// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2025-10-05

#ifndef PATHTRIE_H_
#define PATHTRIE_H_

#include <cstdint>
#include <map>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

namespace pyftpfs {

// Represents `/` as both the path separator and absolute root segment.
inline constexpr std::string_view kPathSeparator{"/", 1};

// Places the absolute root `/` first and sorts other segments lexicographically.
// Transparent lookup avoids temporary string allocations.
struct PathSegmentComparator {
    // Allows allocation-free lookup in the map.
    using is_transparent = void;

    bool operator()(std::string_view left, std::string_view right) const noexcept
    {
        // The root sorts before every different segment, but not before itself.
        if (left == kPathSeparator) {
            return right != kPathSeparator;
        }

        // The left side is not the root, so it sorts after a root on the right.
        if (right == kPathSeparator) {
            return false;
        }

        return left < right;
    }
};

struct TrieNode;

// Maps each segment to its owned child node. The comparator keeps `/` first
// and allows allocation-free lookup.
using TrieChildren =
    std::map<std::string, std::unique_ptr<TrieNode>, PathSegmentComparator>;

struct TrieNode {
    // Lets cleanup walk toward the root without a stack.
    TrieNode *parent{nullptr};

    // Lets cleanup erase this node directly from its parent's map.
    TrieChildren::iterator parent_entry{};

    // Owns this node's child nodes, keyed by path segment.
    TrieChildren children;
};

// Forward-declared for the friend declaration below.
class PathTrieIterator;

class PathTrie {
public:
    PathTrie();
    ~PathTrie();

    // Removes all stored paths.
    void Clear();

    // Adds the path's segments to the trie.
    void Insert(const std::string &path);

    // Returns all unique paths in preorder.
    std::vector<std::string> GetAllUniquePaths() const;

private:
    // Holds all paths, with absolute paths nested below the `/` child.
    std::unique_ptr<TrieNode> root_;

    // Incremented by each `Insert()` and `Clear()` call so iterators detect changes.
    std::uint64_t mutation_version_{0};

    // Destroys trie nodes iteratively without recursion or heap allocation.
    static void DestroyTrieNodesIteratively(std::unique_ptr<TrieNode> &root);

    // Returns the child for segment, creating it if needed.
    static TrieNode *FindOrCreateChild(TrieNode *node, std::string_view segment);

    // Gives the iterator access to the tree and mutation counter.
    friend class PathTrieIterator;
};

} // namespace pyftpfs

#endif
