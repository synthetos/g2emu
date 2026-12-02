# g2view reader regression fixture

`g2view-cb0f829.js` is the unmodified GPL-2.0-only `viewer/viewer.js` from
synthetos/g2view commit cb0f829aa2bf5bfaef91042028ef70d87ddc69d6.
SHA-256: `b85a21fed305416cda383687286d8cfc7da699aff4cedaf910ee61140e280673`.

The full snapshot preserves provenance; tests evaluate only its pure decoding
functions. It makes the producer-to-reader regression run by default without
access to the private viewer repository. Node.js is required for the full checker
suite. Set `G2VIEW_READER=/absolute/path/to/viewer.js` to check a current reader
instead. When refreshing the fixture, copy the real source and update provenance;
do not repair a regression by editing the snapshot's decoding algorithm.

This protects current producer output against the approved reader and tests
continuation/reversal after a reverse predecessor, exact tick reconstruction,
predecessor interval use, and single-file/indexed equivalence. Future reader changes
must also run this test with G2VIEW_READER set to their source; a frozen fixture
cannot detect changes made only in another repository.
