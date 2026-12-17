# ADR 0002: Separate body and furniture roots

- **Status:** Accepted for v0.1
- **Date:** 2026-12-17

## Context

Page headers, footers, marginalia, and backgrounds are physically present in a document but are not necessarily part of its semantic reading flow.

## Decision

Represent main reading flow under `Document.body` and non-body material under `Document.furniture`. Every item also carries a layer label. Layout coordinates are not used to infer whether content is body or furniture.

## Consequences

- Consumers can render/extract semantic text without repeating headers and footers.
- Parsers preserve furniture classification when available.
- Missing classification must not be guessed from position alone.
