from harnessgraph.manifest import count_sources, load_manifest


def test_load_manifest_counts_research_sources() -> None:
    manifest = load_manifest()

    counts = count_sources(manifest)

    assert counts.papers == 7
    assert counts.repos == 14
    assert counts.docs == 9
