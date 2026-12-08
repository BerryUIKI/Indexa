# Architecture Decision Records

This directory records architecture decisions that are expensive to reverse. The process is defined in [Engineering Process](../engineering-process.md).

## Format

```text
# ADR-NNNN: Title

- Status: proposed | accepted | superseded by ADR-XXXX
- Date:
- Issue:
- Related:

## Context
## Decision
## Rationale
## Alternatives considered
## Consequences
## Verification
## Open questions
```

## Rules

- Number sequentially. Do not renumber or delete an ADR.
- An accepted ADR is not edited to change its meaning. Write a new ADR that supersedes it.
- The issue that produced the decision links to the ADR, and the ADR links back to the issue.
- Implementation pull requests reference the ADR they implement.

## Index

| ADR | Title | Status | Issue |
|---|---|---|---|
| 0001 | [Single-core architecture](0001-single-core-architecture.md) | Accepted | #9 |
| 0002 | [Knowledge Base metadata isolation](0002-kb-metadata-isolation.md) | Accepted | #1 |
| 0003 | [Vector index isolation](0003-vector-isolation.md) | Accepted | #1 |
| 0004 | [File identity chain](0004-file-identity-chain.md) | Accepted | #2 |
| 0005 | [Linked Storage history policy](0005-linked-storage-history.md) | Accepted | #2 |
| 0006 | [Citation anchors and versioning](0006-citation-anchors.md) | Accepted | #2 |
| 0007 | [Claim–Evidence model](0007-claim-evidence-model.md) | Accepted | #3 |
| 0008 | [Index consistency](0008-index-consistency.md) | Accepted | #4 |
| 0009 | [Parsing stack](0009-parsing-stack.md) | Accepted | #5 |
| 0011 | [Evaluation baseline](0011-evaluation-baseline.md) | Accepted | #7 |
| 0012 | [Server tenancy evolution](0012-server-tenancy.md) | Accepted | #8 |
| 0013 | Retention and purge policy | Planned | — |
| 0014 | [Source location uniqueness under hard links](0014-source-location-uniqueness.md) | Accepted | #2 |
| 0015 | [Local service boundary and HTTP API v1](0015-local-service-boundary.md) | Accepted | #9 |
| 0016 | [Gold versioning and the public-slice annotations](0016-gold-versioning-public-annotations.md) | Accepted | #7, #9 |

ADR-0001 was reserved by the architecture review and is now recorded and accepted
for the G3 gate in issue #9. Every recorded decision is accepted; ADR-0013
(retention and purge) remains planned.
