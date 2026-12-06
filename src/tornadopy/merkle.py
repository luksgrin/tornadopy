"""Fixed-depth MiMC Merkle tree, matching Tornado's ``fixed-merkle-tree`` usage.

Reconstructs the deposit tree from on-chain commitments so a withdrawal can
produce the ``root`` / ``pathElements`` / ``pathIndices`` the circuit expects.

The tree is curve-aware: ``curve`` selects the scalar field the MiMCSponge node
hash (key 0) and the zero leaf ``keccak256("tornado") mod r`` live in. The
default is the v2 default curve (BLS12-381); ``curve="bn254"`` is exactly the
original Tornado tree (the legacy code passes it explicitly).
"""
from . import mimc
from .curves import DEFAULT_CURVE, get_curve


class MerkleTree:
    def __init__(self, height, leaves=None, zero_value=None, curve=DEFAULT_CURVE):
        self.height = height
        self.curve = get_curve(curve).id
        if zero_value is None:
            zero_value = mimc.zero_value(self.curve)

        def hash_left_right(left, right):
            return mimc.hash_left_right(left, right, self.curve)
        leaves = [int(x) for x in (leaves or [])]

        # Precompute the zero subtree root at every level.
        self.zeros = [zero_value]
        for i in range(height):
            self.zeros.append(hash_left_right(self.zeros[i], self.zeros[i]))

        # Build the tree bottom-up; layer 0 holds the leaves.
        self.layers = [leaves]
        for level in range(height):
            current = self.layers[level]
            nxt = []
            for i in range(0, len(current), 2):
                left = current[i]
                right = current[i + 1] if i + 1 < len(current) else self.zeros[level]
                nxt.append(hash_left_right(left, right))
            self.layers.append(nxt)

    def root(self):
        top = self.layers[self.height]
        return top[0] if top else self.zeros[self.height]

    def path(self, index):
        """Return (pathElements, pathIndices) for the leaf at `index`."""
        if index < 0 or index >= len(self.layers[0]):
            raise IndexError("leaf index out of range")
        path_elements = []
        path_indices = []
        for level in range(self.height):
            current = self.layers[level]
            if index % 2 == 0:
                sibling = current[index + 1] if index + 1 < len(current) else self.zeros[level]
                path_indices.append(0)
            else:
                sibling = current[index - 1]
                path_indices.append(1)
            path_elements.append(sibling)
            index //= 2
        return path_elements, path_indices
