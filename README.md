# ServerGodz Apps repository

This repository holds the signed Flatpak repository that ServerGodz devices
install marketplace apps from. You never edit the `repo` branch by hand: the
`publish` workflow signs every change and GitHub Pages serves it.

## One-time setup

1. Create this repository from `marketplace/apps-repo-template/` in the
   provisioner repo, and copy in the publisher:

   ```bash
   cp -r ../servergodz-provisioner/tools/sgz ./sgz
   cp ../servergodz-provisioner/marketplace/policy.json ./policy.json
   ```

2. Create the signing key on a trusted machine and store it as Actions secrets:

   ```bash
   ./sgz/sgz keygen ~/servergodz-apps-key
   gh secret set SGZ_GPG_PRIVATE_KEY --repo MrSynthetic/servergodz-apps < ~/servergodz-apps-key/private.asc
   gh secret set SGZ_GPG_KEY_ID --repo MrSynthetic/servergodz-apps --body FINGERPRINT
   ```

   Back up `~/servergodz-apps-key` offline, then delete `private.asc` from the
   workstation. The public key (`public.gpg`) is built into ServerGodz OS.

3. Give the workflow its own key for the `repo` branch, then lock the branch
   so nothing else can push to it, delete it or rewrite its history:

   ```bash
   ssh-keygen -t ed25519 -N '' -C servergodz-apps-publisher -f deploy_key
   gh repo deploy-key add deploy_key.pub --repo MrSynthetic/servergodz-apps --allow-write --title "publish workflow"
   gh secret set SGZ_DEPLOY_KEY --repo MrSynthetic/servergodz-apps < deploy_key
   shred -u deploy_key deploy_key.pub
   gh api -X POST repos/MrSynthetic/servergodz-apps/rulesets --input - <<'JSON'
   {"name": "Signed store branch", "target": "branch", "enforcement": "active",
    "conditions": {"ref_name": {"include": ["refs/heads/repo"], "exclude": []}},
    "rules": [{"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "update"}],
    "bypass_actors": [{"actor_type": "DeployKey", "bypass_mode": "always"}]}
   JSON
   ```

   Create the ruleset after the first publish (step 4) if the `repo` branch
   does not exist yet: the first push creates it.

4. Publish anything once (so the `repo` branch exists), then enable GitHub
   Pages: Settings → Pages → Deploy from a branch → `repo` / root.
   Devices use `https://mrsynthetic.github.io/servergodz-apps/`.

## Publishing

```bash
export SGZ_APPS_REPO=MrSynthetic/servergodz-apps
sgz app check my-app.flatpak            # what it asks for, and whether it passes
sgz app publish my-app.flatpak          # beta channel (your test units)
sgz app promote uk.co.example.MyApp     # beta → stable (customers)
sgz app withdraw uk.co.example.MyApp --channel stable
```

Build apps with `flatpak-builder` and export a bundle with
`flatpak build-bundle REPO my-app.flatpak APP_ID BRANCH`. A bundle must:

- target `x86_64` and a supported runtime (see `policy.json`);
- export `APP_ID.desktop`, a hicolor icon named `APP_ID`, and a metainfo file
  with a name, summary and release version (flatpak-builder then generates
  the store listing automatically);
- ask only for permissions in `policy.json`. Host or home folder access,
  `devices=all`, the session/system bus sockets and talking to Flatpak itself
  are always refused.

## Security model

- Devices trust exactly one key: this repository's. Anything unsigned, signed
  by another key, or modified in transit is refused before it is installed.
- The permission policy is checked here when publishing and again on the
  device before install.
- Anyone with write access to this repository, or the signing key, can ship
  code to every device. Keep collaborators minimal, require 2FA. The `repo`
  branch ruleset lets only the workflow's deploy key push to it.
- GitHub Pages limits a site to 1 GB and 100 GB/month of transfer. The
  workflow keeps three builds per channel; move to dedicated hosting before
  you outgrow that.
