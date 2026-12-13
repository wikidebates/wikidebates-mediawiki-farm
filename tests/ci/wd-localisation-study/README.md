# Localisation CDB lazy verification study (#398)

TEST ONLY. The previous cross-version compatibility campaign 49098000458
passed all four combinations of installed fcb3bc12 and experiment
1ff2d5e4 readers/writers. Its results are retained on issue #398.
The next campaign compares the exact previous implementation 1ff2d5e4
with the exact workflow head using the same native CDB fixtures on one
runner. The on-disk preload binding format is unchanged. Check identical
origin maps, all message/source digests, selected message origins,
diagnostic reasons, content and CDB read counts across both versions.
In addition to cold text loading, time a cold selection of eight
preloaded keys, a non-preloaded key and a repeated key to include the
cost of the deferred validation. Five samples per phase. Cold means new
objects/readers with the OS cache warm. Not production measurements.

Instrumentation counts actual selected software keys outside timed
regions. No text recorded by the instrument. No new backend, no SQL
introduced by the changed validation, no replay authority or production
changes. This fixture is not a representative Wikidebates page sample.
