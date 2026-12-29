# A conversation is about one model, and its phases guide without blocking

Extends ADR 0004. The testbed's code works out the phase of a conversation and tells the agent, but no phase blocks a tool. The code enforces only one thing: after the first approved run, a conversation stays with one model type on one machine, and a changed model file needs the user's confirmation that it is a fix of the model already tested.

We considered letting each phase allow only its own tools. Debugging needs the tools of every other phase, and blocking tools doesn't stop off-topic replies. We also considered locking a conversation to one model file, which would separate a retrained model from the run it fixes. The cost is that keeping to the task depends on the model following its instructions, and that the testbed takes the user's word that a file is a fix.
