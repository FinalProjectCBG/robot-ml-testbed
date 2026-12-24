# Plugins are trusted code, loaded only from the repo's folders

Model types, test plugins, simulators and LLM backends can be added to the testbed as folders. Their code is **trusted and not sandboxed**. A Python class runs inside the testbed, so it could change how a model is judged or read the secrets a run was given. A simulator that is a program of its own runs with the user's account and gets the run's secrets too.

What limits the risk is where plugins come from. The testbed searches only its own plugin folders in the repo. No request, setting or environment variable can point it at another place, and nothing is downloaded. Adding a plugin therefore means putting files into the repo, where they can be reviewed like any other code.

We considered three alternatives:
- **A sandbox** around plugin code. A simulator needs the GPU, large packages and sometimes the network, and a test plugin has to change what the model sees and does. A sandbox that allows all that protects little, and one that doesn't would break most plugins.
- **Installed Python packages** that announce themselves as plugins. Installing a package for another reason could then add code to the testbed without anyone choosing it.
- **A folder named in the test request or in a setting.** The chat agent writes test requests, and text it reads on a remote machine can carry a prompt injection. A request that could name a folder could make the testbed run code from it.

The cost is that the user has to review a plugin before copying it in, because the testbed can't tell a harmful one from a good one.
