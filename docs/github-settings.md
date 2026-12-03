# GitHub repository settings

The default branch is `main`. Windforma uses pull requests, engineering issue forms and GitHub Actions to test the Python package, native OpenFOAM workflows and the browser. The repository owner can configure these GitHub controls.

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

The distribution workflow checks the source archive, wheel and CLI image on pull requests and on `main`. Pushing a matching version tag publishes the engineering preview and its versioned image. Release notes live under `docs/releases/`. [Distribution workflow](../.github/workflows/distribution.yml)
