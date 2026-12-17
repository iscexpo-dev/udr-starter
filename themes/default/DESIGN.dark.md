---
version: alpha
name: UDR Editorial Dark
description: A dark counterpart to UDR Editorial Light for low-light reading surfaces.
colors:
  primary: "#7AA7F0"
  on-primary: "#101828"
  secondary: "#A6B1C2"
  background: "#0F141B"
  surface: "#1B2330"
  on-surface: "#E6EAF2"
  muted: "#8B98AB"
  border: "#2E3A4D"
  success: "#4CC38A"
  warning: "#E8A33D"
  error: "#F97066"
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
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    rounded: "{rounded.md}"
    padding: "{spacing.sm} {spacing.md}"
layout:
  contentMaxWidth: 72rem
  pageGutter: "{spacing.lg}"
  readingMeasure: 72ch
accessibility:
  textContrastTarget: "WCAG-AA"
  focusRing:
    width: 2px
    style: solid
    color: "{colors.primary}"
  reducedMotion: true
---

# Design System: UDR Editorial Dark

## Overview

The dark counterpart to UDR Editorial Light. Surfaces stay deep and desaturated; the primary accent shifts lighter so it remains legible on dark backgrounds. Content remains the visual priority.

## Colors

`background` is the page canvas, `surface` carries cards and panels, and `on-surface` is the default text color. The primary accent is used sparingly for the principal action, selected state, and meaningful links.

## Typography

Identical to the light system; only color relationships change.
