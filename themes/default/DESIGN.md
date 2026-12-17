---
version: alpha
name: UDR Editorial Light
description: A calm, readable document-first design system for reports, manuals, and long-form content.
colors:
  primary: "#2457A7"
  on-primary: "#FFFFFF"
  secondary: "#536273"
  background: "#FFFFFF"
  surface: "#F5F7FA"
  on-surface: "#19232E"
  muted: "#667085"
  border: "#D8DEE7"
  success: "#18794E"
  warning: "#A15C00"
  error: "#B42318"
typography:
  display:
    fontFamily: "Inter, sans-serif"
    fontSize: 2.5rem
    fontWeight: 700
    lineHeight: 1.1
  heading:
    fontFamily: "Inter, sans-serif"
    fontSize: 1.5rem
    fontWeight: 650
    lineHeight: 1.25
  body:
    fontFamily: "Inter, sans-serif"
    fontSize: 1rem
    fontWeight: 400
    lineHeight: 1.65
  caption:
    fontFamily: "Inter, sans-serif"
    fontSize: 0.875rem
    fontWeight: 400
    lineHeight: 1.45
rounded:
  none: 0px
  sm: 4px
  md: 8px
  lg: 14px
  pill: 9999px
spacing:
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
  xxl: 48px
motion:
  quick:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  standard:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    rounded: "{rounded.md}"
    padding: "{spacing.sm} {spacing.md}"
  button-primary-hover:
    backgroundColor: "#1B468B"
  card-outlined:
    backgroundColor: "{colors.background}"
    textColor: "{colors.on-surface}"
    rounded: "{rounded.md}"
    borderColor: "{colors.border}"
  input-default:
    backgroundColor: "{colors.background}"
    textColor: "{colors.on-surface}"
    borderColor: "{colors.border}"
layout:
  contentMaxWidth: 72rem
  pageGutter: "{spacing.lg}"
  readingMeasure: 72ch
  grid:
    columns: 12
    gap: "{spacing.md}"
breakpoints:
  compact: 40rem
  medium: 64rem
  wide: 80rem
elevation:
  card: "0 1px 3px rgba(16, 24, 40, 0.08)"
  dialog: "0 16px 48px rgba(16, 24, 40, 0.18)"
shapes:
  divider: 1px
accessibility:
  textContrastTarget: "WCAG-AA"
  focusRing:
    width: 2px
    style: solid
    color: "{colors.primary}"
  reducedMotion: true
  minimumTargetSize: 44px
patterns:
  document-header:
    description: A clear title, optional metadata, and one primary action.
  data-table:
    description: Use a persistent header row, aligned numeric columns, and visible row boundaries.
---

# Design System: UDR Editorial Light

## Overview

A restrained editorial system for reading, authoring, and reviewing structured documents. It should feel dependable, precise, and calm. Content is the visual priority: hierarchy comes from typography, spacing, and alignment before decoration.

## Colors

The blue primary is reserved for the principal action, selected state, and meaningful links. Neutral surfaces carry most of the interface. Functional colors communicate status and must not be used as decoration.

## Typography

Use the display style only for document titles and major landing-page statements. Headings should be compact and scannable. Body copy prioritizes comfortable long-form reading. Numeric table columns should use tabular figures where available.

## Layout

Prefer a centered reading measure for prose and a wider canvas for tables, diagrams, and multi-column layouts. On narrow screens, collapse secondary navigation and allow wide tables to scroll rather than compressing text beyond readability.

## Elevation & Depth

Use elevation sparingly for floating controls, menus, and dialogs. Prefer borders and surface contrast for ordinary cards and document regions.

## Shapes

Use the same medium radius for cards, fields, and buttons. Reserve pill shapes for compact status chips and toggles.

## Motion & Micro-interaction

Motion should explain state changes, not decorate the interface. Honor reduced-motion preferences and avoid large spatial transitions in reading surfaces.

## Voice & Content Strategy

Use direct, plain language. Labels describe actions or content, not internal implementation. Errors state what happened and how to recover.

## Components

- **Primary button:** one dominant action per region; use `button-primary` tokens.
- **Secondary button:** neutral surface, visible border, no competing accent fill.
- **Document card:** outlined surface; avoid unnecessary shadow.
- **Table:** strong column alignment, subtle row separators, semantic header cells.
- **Input:** persistent label, clear focus ring, helper text when the format is not obvious.

## Do's and Don'ts

- Do keep prose at a comfortable reading width.
- Do preserve semantic heading order and visible keyboard focus.
- Do ensure normal text meets WCAG AA contrast (4.5:1) where color values can be evaluated.
- Don't use primary blue for every interactive element.
- Don't encode status using color alone.
- Don't animate document text or page furniture in ways that distract from reading.
