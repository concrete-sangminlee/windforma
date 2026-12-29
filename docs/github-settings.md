# GitHub repository settings

The default branch is `main`. Windforma uses pull requests, engineering issue forms and GitHub Actions to test the Python package, native OpenFOAM workflows and the browser. The repository owner can configure these GitHub controls.

## About and social preview

On the repository home page, use the gear beside **About**. The following description and topics describe the current release and its engineering scope.

> Open-source workbench for building wind and structural response. OpenFOAM facade pressures and story loads, KDS and ASCE wind loads, and OpenSees frame, earthquake and gust time-history analysis in one application.

```text
wind-engineering earthquake-engineering time-history-analysis openfoam opensees openseespy python cfd computational-fluid-dynamics building-aerodynamics wind-loads structural-engineering structural-analysis structural-dynamics building-design wind-tunnel atmospheric-boundary-layer pressure-coefficient webgl
```

Set the website field after verifying the published documentation address. The repository cover is in the README, and GitHub provides a separate social-preview setting for shared links. Open **Settings → General → Social preview** to upload and inspect the prepared image. [Preview image](images/social-preview.jpg)

## Protect main

Download the [Windforma main ruleset](https://github.com/concrete-sangminlee/windforma/raw/refs/heads/main/docs/windforma-main.ruleset.json). In [repository rulesets](https://github.com/concrete-sangminlee/windforma/settings/rules), choose **New ruleset → Import a ruleset** and select the downloaded JSON file. Confirm **Enforcement status** is **Active** and save. The preset blocks deletion and force pushes, requires a pull request and ten passing GitHub Actions checks, and permits a solo maintainer to merge with zero required approvals. It applies only to `refs/heads/main`.

Alternatively, run `python3 scripts/configure-github-repository.py --main-only --apply` from a checkout with the owner's GitHub CLI login. To verify the effective rules using either method, run `python3 scripts/configure-github-repository.py --main-only`.

## Apply and verify the repository settings

From a current checkout, use Git, Python 3.11 or newer, and GitHub CLI signed in to the account that administers Windforma. Run once to apply the repository settings and check the result.

```sh
python3 scripts/configure-github-repository.py --apply
```

Omit `--apply` for a read-only audit. Each feature reports its own result. Exit code 0 means every automated check passed, 1 means a setting or web action is pending, and 2 means an access, network or service error prevented a check. The command continues with independent settings after a failure. The Projects step needs write access to the owner's GitHub Projects. If GitHub CLI requests an additional OAuth scope for Projects, run `gh auth refresh -h github.com -s project` on the owner's computer.

The command checks the required job names against runs on `main` before creating a ruleset. It preserves existing rulesets, an existing Pages publication source and a different About website. It checks the public documentation for up to two minutes before setting the About URL. If the first deployment takes longer, rerun the same command after the Pages build finishes.

Complete these two actions in the GitHub web interface.

1. Open the [new wiki page](https://github.com/concrete-sangminlee/windforma/wiki/_new), set the title to **Home**, and paste the [wiki home source](https://github.com/concrete-sangminlee/windforma/raw/refs/heads/main/docs/wiki-home.md). If Home already exists, add the missing guide links to it.
2. Open [General settings](https://github.com/concrete-sangminlee/windforma/settings), upload the [1280 × 640 social preview](https://raw.githubusercontent.com/concrete-sangminlee/windforma/main/docs/images/social-preview.jpg) under **Social preview**, and inspect the crop. The audit can confirm that GitHub serves a custom image. Visual approval happens in Settings.

## Settings reference

| Feature | Owner settings and verification |
| --- | --- |
| Protect the default branch | Open **Settings → Rules → Rulesets → New branch ruleset**, set enforcement to **Active**, and target the default branch. Enable **Restrict deletions**, **Block force pushes**, **Require a pull request before merging**, and **Require status checks to pass**. A solo maintainer can select zero required approvals. Select the nine CI checks and **Build and test release artifacts** once they have run. |
| Documentation site | Open **Settings → Pages → Deploy from a branch**, choose **main** and **/docs**, then save. Open the published site from Settings and put its confirmed URL in the About website field. The same landing page is available in the repository. [Documentation](index.md) |
| Private vulnerability reports | Enable **Private vulnerability reporting** in **Settings → Advanced Security**. Confirm that **Security → Report a vulnerability** opens a private form. Review Dependabot alerts and security updates in the same settings. The version-controlled CodeQL workflow analyzes Python and JavaScript on pull requests, on main and weekly. [Security reporting policy](../SECURITY.md) |
| Discussions | Enable **Discussions** in **Settings → General → Features**. Use Q&A for modeling questions and Ideas for proposals. Reproducible defects and benchmarks have dedicated issue forms. |
| Projects and milestones | In **Projects**, create a board, link it to this repository and add its existing issues. Use the GitHub release milestone to review completed engineering work. [Milestones](https://github.com/concrete-sangminlee/windforma/milestones) |
| Wiki | Open **Wiki → Create the first page**. Link the home page to the version-controlled workspace, validation and contribution guides. |
| Social preview | In **Settings → General → Social preview**, upload the project's 1280 × 640 preview and check the crop. [Download the image](https://raw.githubusercontent.com/concrete-sangminlee/windforma/main/docs/images/social-preview.jpg) |
| Container package visibility | Open the repository-linked **Packages → windforma → Package settings** and check visibility. For public distribution choose **Public** and test a pull while signed out. GitHub Packages maintains a visibility control separate from repository visibility. |

The distribution workflow checks the source archive, wheel and CLI image on pull requests and on `main`. Release notes live under `docs/releases/`, and the version comes from `pyproject.toml`. There are two ways to publish the engineering preview and its versioned image:

- **With a button.** Open **Actions → Distribution → Run workflow**, keep the branch `main`, tick the box that publishes the version, and choose **Run workflow**. The workflow builds and tests the files, checks that every test of that commit has passed and that the version is new, and then creates the tag and the release together. If something is missing it publishes nothing and says what.
- **With a tag.** Push a tag named after the version, such as `v0.13.0`.

Do not create the release by hand on the releases page: the workflow could not add its files to it. [Distribution workflow](../.github/workflows/distribution.yml)
