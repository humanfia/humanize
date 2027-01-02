# Workload flow examples

A workload flow produces files, such as rendered scenes, videos or generated reports, instead
of a code change. The conventions for roles, inputs, previews, budgets, stages, acceptance and
recovery are in [docs/builder/workloads.md](../../docs/builder/workloads.md).

- `minimal/postcard/` is the smallest flow that follows the conventions: a deterministically
  generated PNG preview, an independent reviewer returning a typed verdict, and accepted files
  registered with a manifest. It is the same flow printed on the guide page.
- `template/` is a runnable skeleton with a text preview and the same stage, review and manifest
  shape. Copy it, rename the flow and replace the marked `render`, `preview_of` and `check`
  functions.

To run the minimal example in a project, copy it into the project's flow directory:

```sh
mkdir -p .hmz/flows
cp -r examples/workloads/minimal/postcard .hmz/flows/
```

To start a new flow from the template:

```sh
cp -r examples/workloads/template .hmz/flows/my_workload
```
