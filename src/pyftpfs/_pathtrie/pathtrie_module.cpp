// -*- coding: utf-8 -*-

// Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
// Created date: 2025-10-05

#include <string>
#include <utility>

#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include "pathtrie.h"
#include "pathtrie_iterator_postorder.h"
#include "pathtrie_iterator_preorder.h"

namespace py = pybind11;

namespace {

// Returns the next path and ends iteration when no paths remain.
py::object
NextPathOrStopIteration(pyftpfs::PathTrieIterator &iterator)
{
    auto path = iterator.Next();
    if (!path) {
        throw py::stop_iteration();
    }

    // Convert before returning so a failed conversion can retry this path.
    try {
        return py::cast(*path);
    } catch (...) {
        // The iterator has advanced, so keep this path for the next call.
        iterator.RestorePendingPath(std::move(*path));

        throw;
    }
}

} // namespace

PYBIND11_MODULE(_pathtrie, m) {
    m.doc() = "High-performance unique path generator using a trie.";

    py::class_<pyftpfs::PathTrieIterator>(m, "PathTrieIterator")
        .def("__iter__",
             &pyftpfs::PathTrieIterator::AsIterator,
             py::return_value_policy::reference_internal,  // keeps the source iterator alive
             "Returns self as an iterator.")
        .def("__next__",
             &NextPathOrStopIteration,
             "Returns the next unique path string.");

    // The base class `PathTrieIterator` provides `__iter__` and `__next__` to both
    // concrete iterator types.
    py::class_<pyftpfs::PathTrieIteratorPreOrder, pyftpfs::PathTrieIterator>(
        m, "PathTrieIteratorPreOrder");

    py::class_<pyftpfs::PathTrieIteratorPostOrder, pyftpfs::PathTrieIterator>(
        m, "PathTrieIteratorPostOrder");

    // Iterators hold a reference to the trie, so keep it alive as long as they exist.
    py::class_<pyftpfs::PathTrie>(m, "PathTrie")
        .def(py::init<>())
        .def(
            "__iter__",
            [](pyftpfs::PathTrie &self) {
                return pyftpfs::PathTrieIteratorPreOrder(self);
            },
            py::keep_alive<0, 1>(),  // keeps the trie alive while the preorder iterator exists
            "Returns an iterator over all unique paths. Mutations invalidate active iterators.")
        .def(
            "__reversed__",
            [](pyftpfs::PathTrie &self) {
                return pyftpfs::PathTrieIteratorPostOrder(self);
            },
            py::keep_alive<0, 1>(),  // keeps the trie alive while the postorder iterator exists
            "Returns all unique paths in post-order (children before parents). "
            "Mutations invalidate active iterators.")
        .def("clear", &pyftpfs::PathTrie::Clear, "Clears the entire trie.")
        .def("insert",
             &pyftpfs::PathTrie::Insert,
             py::arg("path"),
             "Inserts a path that has already been normalized by the caller.")
        .def("get_all_unique_paths",
             &pyftpfs::PathTrie::GetAllUniquePaths,
             "Returns all unique paths as a list of strings.");
}
