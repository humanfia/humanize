# Behavior Specification: sdk-js

## Purpose

Provide the JavaScript and TypeScript client `@humanfia/hmz-sdk` declared in `protocol/sdk-js/sdk/index.d.ts`, over WebSocket and Tauri pipe transports.

## Out of Scope

- `OOS-001`: Exporting public symbols or TypeScript types absent from `protocol/sdk-js/sdk/index.d.ts`.
- `OOS-002`: Accessing local filesystems, environment variables, or child processes directly from JavaScript.
- `OOS-003`: Rendering DOM elements or UI state.

## Requirements

### Requirement: REQ-SDKJS-008 Modules that a browser loads as they are

The modules that the `@humanfia/hmz-sdk` package publishes SHALL import nothing but one another, each by a relative path that ends in `.js`.

#### Scenario: Copied into a page
- **GIVEN** the files of `src/` copied unchanged into a directory that a web server serves
- **WHEN** a page imports `index.js` from it with no bundler and no import map
- **THEN** every export declared in `protocol/sdk-js/sdk/index.d.ts` is there
