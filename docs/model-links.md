# Review a public model in Workspace

Sign in to the shared site and open **Workspace**. Send one public Hugging Face or GitHub link, or open **Saved uploads & links**. You can also send the name of a model that the lab offers, such as `Try Reach arm`. When **Workspace chat** is available, describe the test in ordinary language. For example, ask “Test Reach arm in MuJoCo on the long arm with the default task and sensor-offset.” You can correct a choice before approving. When planning chat is unavailable, the model input still works and **Advanced setup** lets you choose the simulator, task and scenarios.

Use an HTTPS repository link or the provider’s `tree/<revision>/<folder>` or `blob/<revision>/<file>` page. Hugging Face `resolve` links also work. Use simple names without URL parameters, fragments or credentials. The lab site checks public metadata and small JSON configuration files. The offline demo uses only the responses supplied at startup.

- For one eligible checkpoint, Workspace selects it automatically. For several, choose one or cancel the selection. A broad repository can require a more specific folder or file link.
- **Review test** shows the repository, checkpoint, adapter, full revision and total download size. Expand **Required files** for individual sizes and digests. Check the other test choices and any exclusions before approval.
- **Update revision** looks up the same checkpoint again at the original link. This clears the previous review. A branch moving on its own cannot change a reviewed revision.
- **Upload model** accepts private NumPy policies up to 4 MiB both uploaded and expanded. To reuse one in another conversation, open **Saved uploads & links**, select it and click **Use upload**. Your [private conversation history](account-access.md#private-conversation-history) keeps it until you delete the last conversation using it.
- Workspace saves the public link, checkpoint and pinned revision. Public weights use the worker cache. A linked NumPy file can only be checked for policy structure and joint compatibility after its bytes have been verified.

Supported public checkpoints include NumPy `.npz` control policies, SmolVLA with `config.json` and `model.safetensors`, and Qwen2, Llama or Mistral causal Transformers planners with a tokenizer and chat template. Use safetensors, including indexed planner shards. GitHub supports ordinary Git blobs. Hugging Face also supports LFS files with a public SHA-256 and size. Private or gated repositories, custom model code, pickle weights and unknown file sizes cannot be used. Preview does not run model code or download weights. Execution requires an eligible isolated worker.

## Offer model names

The operator can pass `--named-models names.json` to `scripts/account_ui.py`. Use a JSON object mapping unique display names to public links. For example, the following is a fictional lab model.

```json
{"Reach arm": "https://huggingface.co/lab/reach"}
```

For an offline preview of that model, save the following synthetic provider response as `responses.json`. Include both options when starting the [offline account walkthrough](account-access.md).

```json
{
  "https://huggingface.co/api/models/lab/reach?blobs=true": {
    "id": "lab/reach",
    "sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "private": false,
    "gated": false,
    "siblings": [
      {"rfilename": "arm.npz", "size": 4321, "blobId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
    ]
  }
}
```

```sh
python scripts/account_ui.py --offline-demo --state-dir "$demo" --port 0 \
  --named-models names.json --offline-model-metadata responses.json
```

This example provides metadata for preview only. It has no corresponding model files. The offline demo makes no external provider requests. The hosted site rejects the offline fixture option.

## Confirm the model in Workspace

After Workspace accepts your file or confirms the linked checkpoint, the picker closes. A checkmark beside the model name shows the selection for this conversation. Use **Attach model** to open the picker again. A validation error keeps the picker available so you can correct the file or link. Review the proposal and approve it separately to start the test.

The small CPU example uses [a pinned random Qwen checkpoint](https://huggingface.co/yujiepan/qwen2.5-tiny-random/tree/0354728bb14944308c3134cf48d29302030a72c0) with the reviewed demo-table simulator and its default task. It tests the download, isolation and reporting paths. Random weights cannot demonstrate planning quality. Other checkpoint and simulator combinations keep their existing requirements.
