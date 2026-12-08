# Windows SSH read-only procedure

Use this procedure for an explicitly authorized, read-only check of the Windows machine. This is guidance, not standing authorization for access or changes.

## Before connecting

1. Confirm with the operator that the Windows host is online and obtain its current endpoint and account name through an approved channel. Do not put machine-specific endpoints, usernames, key fingerprints, or credentials in this repository.
2. Use normal SSH host-key verification. If the host key is unknown or has changed, stop and verify it with the operator through a trusted channel. Never bypass verification with `StrictHostKeyChecking=no`.
3. Try the configured public key first. If it is rejected, use only the human-facing askpass flow with operator approval. Never request a password in chat, place it in a command, or read, record, or store it.

## Read-only checks

On the current Windows SSH setup, simple `cmd.exe /c` commands have been more reliable than PowerShell pipelines. Quote paths carefully and inspect command output before drawing conclusions. For example, with placeholders replaced locally:

```text
ssh <account>@<current-endpoint> "cmd.exe /c dir /a C:\\Users\\<account>\\OneDrive\\Desktop"
ssh <account>@<current-endpoint> "cmd.exe /c type \"C:\\Users\\<account>\\OneDrive\\Desktop\\<filename>\""
```

Begin with directory listings or reading a specific file. Do not create, edit, copy, or delete files during a read-only check.

## Scope and recording

Record only the necessary verification result and limitations. Keep raw machine-specific evidence outside this repository. Any write, configuration change, or broader access requires separate, explicit operator authorization.
