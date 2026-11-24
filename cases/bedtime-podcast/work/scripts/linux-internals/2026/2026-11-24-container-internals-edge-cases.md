---
version: 1
title: Where the Container Abstraction Leaks
language: en-US
collection_id: linux-internals
topic: Docker internals from the kernel's point of view, focused on edge cases — PID 1 semantics, the runc bootstrap, namespace lifetimes, capabilities and user namespaces, bridge networking and embedded DNS, cgroup v2 memory charging and CPU throttling, and overlayfs copy-up
tags:
  [
    Linux,
    Docker,
    runc,
    namespaces,
    capabilities,
    cgroup v2,
    netfilter,
    overlayfs,
  ]
speakers:
  - id: student
    name: Riley
    role: student
  - id: teacher
    name: Morgan
    role: teacher
---

## Script

### student

Welcome back to Linux Under the Hood. Morgan, last time I would have said a container is just a process with namespaces and cgroups. I can recite that sentence. But every time something weird happens in production, a container that won't stop, a port that's somehow open to the internet, a pod that gets OOM-killed while the app swears it's using half its limit, that sentence doesn't help me at all. So tonight I want the version where the abstraction leaks.

### teacher

Good, because the one-sentence version is true but it's lossy. The kernel has no object called a container. There is no container ID anywhere in kernel memory. What exists is a set of independent mechanisms, each with its own lifetime rules, its own permission checks, and its own corner cases. Docker, containerd and runc glue them together, and almost every strange production bug lives in a seam between two of those mechanisms. So tonight we'll go seam by seam: process semantics, the runtime bootstrap, namespaces, privilege, networking, memory and CPU accounting, and the filesystem.

### student

Let's start at the bottom, then. Processes.

### teacher

Let's start even lower. The kernel doesn't really schedule processes. It schedules tasks. Every thread is a task, with its own task structure. What you call a process is a group of tasks that happen to share an address space, a file descriptor table, signal handlers, and a thread group ID. The PID you see in ps is actually that thread group ID. The individual threads have their own IDs, which is why you'll see numbers in the task directory under proc that aren't in ps. Both fork and pthread create go through the same underlying system call, clone. The only difference is which flags you pass: share the memory, share the file table, join the same thread group, or don't.

### student

And namespaces are just more clone flags.

### teacher

Exactly, and that's the first important idea. Every task has a pointer to a small structure called an nsproxy, which in turn points to the mount, UTS, IPC, network, PID-for-children, cgroup and time namespaces the task belongs to. The user namespace hangs off the task's credentials instead, alongside the UIDs and capabilities. So "being in a container" is literally just having different pointers in those two places. Nothing more.

### student

Then let's talk about the thing everyone trips over: PID 1. I know the container's main process is PID 1 inside its namespace. Why does that matter so much?

### teacher

Two reasons, and they're both kernel behavior, not Docker behavior. First, signals. For the init process of any PID namespace, the kernel drops any signal for which the process hasn't installed a handler, if it comes from inside that namespace. The default action is simply never applied. So if your Node or Python app runs as PID 1 and doesn't explicitly handle SIGTERM, docker stop sends SIGTERM, the kernel discards it, Docker waits ten seconds, then sends SIGKILL. SIGKILL does work, because it's coming from the parent namespace and the kernel makes an exception for SIGKILL and SIGSTOP sent from an ancestor.

### student

So the ten-second shutdown isn't Docker being slow. It's the kernel protecting init.

### teacher

Right. And there's a subtler variant. If your Dockerfile uses the shell form of CMD, just a plain string instead of a JSON array, Docker actually runs slash bin slash sh dash c and your string. Now the shell is PID 1, your app is its child, and most shells don't forward SIGTERM to their children. Your app never even sees the signal. Some shells will exec the last command directly, which accidentally hides the problem, until someone adds a second command with a double ampersand and the behavior silently changes.

### student

That's nasty. What's the second reason?

### teacher

Reaping. When any process exits, it becomes a zombie until its parent calls wait on it. If the parent dies first, the orphan is re-parented, normally to init of its PID namespace. Inside a container, that's your app. If your app spawns subprocesses, say a headless browser, a shell-out to git, or anything that double-forks, and the intermediate process dies, the grandchildren land on your app. If it never calls wait, zombies pile up. Each one holds a PID, and as we'll see later, PIDs are a limited cgroup resource. That's why docker run has a dash dash init flag, which injects tini as PID 1. Tini installs real signal handlers, forwards signals to your process group, and reaps anything that lands on it.

### student

There's one more PID 1 detail I've seen mentioned: what happens when it dies.

### teacher

When init of a PID namespace exits, the kernel sends SIGKILL to every other process in that namespace. No grace period, no SIGTERM. That's actually why a container stops cleanly when its main process exits, and it's also why a sidecar process you started in the background with no supervision is killed mid-write. And one more edge: after init dies, the namespace can't get new processes. A fork inside it fails with "out of memory", which is a famously misleading error message.

### student

Okay. Now the layer above. What actually happens between docker run and my process starting?

### teacher

The Docker CLI sends a request over the Docker socket to dockerd. dockerd handles images, networks and volumes, and then asks containerd, over gRPC, to create a container. containerd launches a shim process per container, containerd-shim-runc-v2, and the shim invokes runc. Runc reads an OCI bundle: a root filesystem directory and a config dot JSON that spells out every namespace, mount, capability, seccomp rule and cgroup limit. Runc does its work and exits. The shim stays.

### student

Why keep the shim?

### teacher

Because something has to be the parent of your container process after runc exits, and it can't be containerd or dockerd, or you couldn't restart or upgrade them without killing every container. The shim marks itself as a child subreaper with a prctl call, so orphans inside the container tree get re-parented to it rather than to the host's systemd. It holds the stdio pipes, collects the exit status, and reports it back to containerd. That's what makes live restore possible.

### student

And inside runc itself? I've heard there's C code in there, even though runc is written in Go.

### teacher

There is, and it's one of my favorite pieces of systems trivia. The Go runtime starts multiple OS threads before your main function ever runs. But some namespace operations require a single-threaded process. You can't join a user namespace with setns if you're multithreaded, and joining a mount namespace has the same restriction. So runc contains a C constructor, called nsexec, that runs before the Go runtime initializes. When runc re-executes itself as runc init, that C code does the namespace dance first: it forks, sets up user namespace mappings while coordinating with the parent over a pipe, unshares or joins the other namespaces, and only then lets Go start.

### student

And then it execs my program.

### teacher

Not immediately. Docker splits creation and start. Runc init finishes setting everything up and then blocks, opening a FIFO called exec fifo. The container exists, its namespaces and cgroup exist, but your binary hasn't been executed yet. When runc start is called, it opens the other end of that FIFO, runc init unblocks, and calls execve. That two-phase design is what lets Kubernetes set up networking for a pod between create and start.

### student

You mentioned runc re-executing itself. Is that where the famous container escape came from?

### teacher

Yes. In 2019, CVE-2019-5736. When runc joins the container, there's a moment where a process inside the container can see runc through proc slash self slash exe, which is a magic link to the running binary on the host. A malicious container could open that link and, once runc exited, write to it, overwriting the runc binary on the host. The next docker exec ran attacker code as root on the host. The fix was that runc now copies itself into a sealed, anonymous memory file, a memfd, and re-executes from that copy, so there's nothing on the host filesystem to overwrite. Newer versions use cheaper tricks, but the idea is the same.

### student

And there was a newer one with file descriptors.

### teacher

CVE-2024-21626, part of what was called Leaky Vessels. Runc had a file descriptor pointing at the host's cgroup filesystem that wasn't closed before the container started. If the image set its working directory to proc slash self slash fd slash seven, the container process started with its current directory on the host filesystem, outside its root. The lesson is general: any file descriptor that crosses a privilege boundary without the close-on-exec flag is a hole. File descriptors are capabilities in the original sense of the word.

### student

Let's go deeper on namespaces themselves. What keeps a namespace alive?

### teacher

A reference count. A namespace exists as long as something refers to it: a task inside it, an open file descriptor on its entry under proc slash PID slash ns, or a bind mount of that entry somewhere. That last one is how ip netns add works. It creates a network namespace with no processes at all and pins it by bind-mounting the namespace file under var run netns. It's also how Kubernetes pods work: a tiny pause container holds the network namespace, and the app containers join it with setns.

### student

PID namespaces are nested, right?

### teacher

They're hierarchical, and a process has a PID in every namespace from its own up to the root. Your container's PID 1 might be 48213 on the host, and both numbers are real. But there are two gotchas. First, the PID namespace a task belongs to never changes. Calling unshare or setns on the PID namespace only affects the children you create afterward. That's why the unshare command needs dash dash fork when you ask for a new PID namespace. Without it, unshare itself stays outside, the shell it runs becomes PID 1, and the first command that shell runs and exits kills the namespace, so the next command fails with that "cannot allocate memory" error.

### student

And the second?

### teacher

The proc filesystem. Proc shows PIDs from the point of view of the PID namespace it was mounted in, not the reader's. If you create a new PID namespace but keep the host's proc mount, ps inside will happily list every host process. You have to mount a fresh proc, which is what dash dash mount dash proc does. And proc leaks in other ways, too. Proc meminfo, proc cpuinfo and proc uptime are not namespaced. They show the host's totals. A tool that sizes itself by reading proc meminfo inside a container with a two gigabyte limit will see the host's sixty-four gigabytes. Projects like LXCFS exist purely to fake those files with a FUSE filesystem.

### student

What about mount namespaces? That seems straightforward. Copy the mount table, done.

### teacher

The copy is straightforward. Propagation is not. Every mount has a propagation type: shared, private, slave, or unbindable. If a mount is shared, mount and unmount events on it propagate to its peers in other namespaces. Systemd makes the root mount shared at boot. So if you naively create a new mount namespace and mount something, it can appear on the host. The unshare tool defaults to making everything private for exactly this reason. Docker exposes propagation on bind mounts. If you bind-mount a host directory with rshared, mounts made inside the container show up on the host, which is what storage drivers in Kubernetes rely on. Get it wrong in the other direction and you see "device or resource busy" when the host tries to unmount something that's still pinned in a container's mount namespace.

### student

And the root filesystem switch, is that just chroot?

### teacher

No, and the difference matters. Chroot only changes the path lookup starting point for one process. A process with CAP_SYS_CHROOT can escape: open a directory, chroot into a subdirectory, then use the open descriptor to walk back up past the new root. Pivot root instead swaps the root mount of the entire mount namespace. Runc pivots into the container's root, then unmounts the old root with a lazy detach, so there's no path back to it at all. On top of that, runc masks sensitive paths: it bind-mounts dev null over files like proc kcore and proc keys, and remounts proc sys and proc sysrq-trigger read-only.

### student

Quickly, the smaller namespaces. Anything surprising there?

### teacher

Two things. IPC namespaces isolate System V shared memory and POSIX message queues, but slash dev slash shm is a separate tmpfs mount, and Docker makes it sixty-four megabytes by default. Chromium, PostgreSQL with parallel queries, and some machine learning data loaders use dev shm heavily and crash with bus errors or "no space left on device". The fix is dash dash shm dash size. And the time namespace, added in kernel 5.6, does not virtualize wall-clock time. It only offsets the monotonic and boot-time clocks, which exists mainly so checkpointed containers can migrate between machines. You still can't give one container a different date.

### student

Let's move to privilege. I know root in a container is UID zero on the host by default. What actually stops it from owning the box?

### teacher

First, let's be precise about what "root" means to the kernel. A task's credentials hold a real, effective, saved and filesystem UID, the same set for GIDs, plus supplementary groups, and five capability sets: permitted, effective, inheritable, bounding and ambient. Permission checks almost never ask "is UID zero". They ask "does the effective set contain this capability, in the user namespace that owns this resource". UID zero matters mostly because execve gives root a full permitted set by default.

### student

And Docker trims those sets.

### teacher

It sets the bounding set to around fourteen capabilities: things like chown, setuid and setgid, kill, net bind service, net raw, mknod, and sys chroot. It drops sys admin, which is the giant catch-all for mount, many namespace operations and dozens of ioctls. It drops net admin, sys module, sys time, sys ptrace and others. The bounding set is a hard ceiling. Nothing executed inside can ever regain a capability outside it, even through a setuid-root binary.

### student

What about a non-root user inside the container? If I add a capability with cap add, does my non-root process get it?

### teacher

This is where the five sets bite. For a non-root UID, execve clears the permitted and effective sets unless the binary has file capabilities or the capability is in the ambient set. Historically that meant cap add did nothing for non-root users, and people were confused. The specific case of binding to port 80 got solved differently: recent Docker versions set the sysctl net ipv4 ip unprivileged port start to zero inside the container's network namespace, so binding low ports doesn't need a capability at all. Which is fine, because that sysctl is per network namespace and doesn't affect the host.

### student

Then seccomp on top.

### teacher

Seccomp attaches a small BPF program to the task that runs on every system call. It sees the system call number and the raw argument values, and returns allow, an error, or kill. Docker's default profile is an allow list that blocks a few dozen calls, including keyctl, kexec, open by handle at, and unshare or clone with the new user namespace flag. One important limitation: seccomp can't dereference pointers. It sees the address of a path string, not the string itself, so it can never filter on file paths. Even if it tried, the memory could change between the check and the use. That's why path-based policy lives in AppArmor or SELinux instead.

### student

And no new privileges?

### teacher

A one-way flag on the task. Once set, execve can never grant more privilege: setuid bits and file capabilities are ignored. Unprivileged processes must set it before they're allowed to install a seccomp filter, otherwise you could filter a setuid binary into misbehaving. Docker lets you set it with a security option, and it's a cheap, strong default.

### student

Now user namespaces. I understand the UID mapping idea. Zero inside maps to a hundred thousand outside. What's the deeper story?

### teacher

The deeper story is that a user namespace grants a full capability set inside it, to its creator, scoped to resources owned by that namespace. A process in a new user namespace genuinely has CAP_SYS_ADMIN, but only over namespaces created by that user namespace, filesystems it's allowed to mount, and so on. It can't load a kernel module or change the host's clock, because those resources belong to the initial user namespace.

### student

That sounds safe.

### teacher

The model is safe. The implementation surface is the problem. Unprivileged user namespaces let any ordinary user reach kernel code that used to require real root: netfilter configuration, certain filesystem mounts, packet sockets. A large fraction of Linux local privilege escalation bugs in the last decade went through that door. That's why some distributions restrict it. Ubuntu, starting with 23.10, gates unprivileged user namespace creation behind AppArmor policy. And it's why Docker's default seccomp profile blocks creating new user namespaces from inside a container.

### student

How does the mapping get written? Who decides that I'm allowed a hundred thousand UIDs?

### teacher

The map is written once, to proc slash PID slash uid map, by a process with the right privileges. An unprivileged user may map only their own UID, one line, and for the GID map they must first write "deny" to the setgroups file, otherwise they could drop a supplementary group and bypass a negative permission. To map a range, you need the setuid helpers newuidmap and newgidmap, which read etc subuid and etc subgid to check what range the administrator granted you. Any UID that isn't mapped shows up as the overflow ID, sixty-five five three four, the "nobody" user. When you see files owned by nobody inside a rootless container, that's an unmapped host UID showing through.

### student

And the volume ownership mess?

### teacher

With a remapped container, a file created by container root is owned by UID one hundred thousand on disk. Share that directory with the host or another container with a different mapping, and ownership is wrong for everyone. The old fix was a recursive chown, which is slow and destructive. Since kernel 5.12 there are idmapped mounts: the mount itself carries a translation, so the same files appear with different owners through different mounts, with nothing rewritten on disk.

### student

Rootless Docker builds on all this?

### teacher

It does, and it has its own seams. A rootless daemon has no capabilities in the initial network namespace, so it can't create a real bridge or veth pair on the host. Networking goes through a user-space TCP/IP stack, slirp4netns or pasta, which is slower and, depending on the port forwarding driver, can lose the client's source IP. Resource limits require cgroup v2 with systemd delegating a subtree to your user. And for comparison: dash dash privileged throws everything away. All capabilities, no seccomp, no AppArmor, all host devices visible. A privileged container can mount the host's disk. Mounting the Docker socket into a container is equivalent too, because whoever can talk to dockerd can start a privileged container.

### student

Networking. A new network namespace starts empty, I add a veth pair, plug one end into the docker zero bridge. What happens to a packet from there?

### teacher

A network namespace owns its interfaces, routing tables, netfilter rules, sockets, and the net branch of proc sys. A packet leaving the container goes out its eth0, which is one end of the veth pair, and appears on the other end in the host namespace, attached to the bridge. Now a subtle point: a pure layer-two bridge wouldn't normally pass traffic through iptables at all. Docker loads br netfilter and enables bridge nf call iptables so bridged frames do hit the iptables chains. That's why container-to-container isolation rules work, and also why some hosts mysteriously break when that module isn't loaded.

### student

And outbound traffic gets masqueraded.

### teacher

Masqueraded, and tracked by conntrack. Every NAT'd flow needs a conntrack entry. On a busy host making lots of short outbound connections, the table fills up, and the kernel starts dropping new packets with a "table full" message in dmesg. From inside the container it looks like random connection timeouts. Inbound, publishing a port adds a DNAT rule in the nat table's PREROUTING chain for traffic from outside, and in OUTPUT for traffic from the host itself.

### student

You mentioned at the start a port that's open to the internet. That's the UFW problem, isn't it?

### teacher

Yes. Publishing dash p eighty eighty colon eighty binds on all interfaces by default. The DNAT happens in PREROUTING, before the routing decision, so the packet is now addressed to the container and is forwarded, not delivered locally. Host firewalls like UFW mostly filter the INPUT chain, which forwarded packets never traverse. Docker's own FORWARD rules accept it. So your firewall says port eighty eighty is closed, and it's wide open. The fixes are to bind the published port to one host address, like one two seven dot zero dot zero dot one, or to put rules in the DOCKER-USER chain, which Docker evaluates before its own.

### student

And hairpin traffic? A container calling its own published port through the host's IP?

### teacher

That's the classic hairpin NAT case: the packet would go out and come back on the same bridge port. Docker handles it either with the userland proxy, the docker-proxy process listening on the host port, or by enabling hairpin mode on the bridge ports. If you disable the userland proxy without hairpin support, those connections silently fail.

### student

Then DNS. The embedded resolver at one two seven dot zero dot zero dot eleven. How does a loopback address inside the container reach dockerd, which is on the host?

### teacher

It never leaves the namespace. When Docker attaches a container to a user-defined network, dockerd enters the container's network namespace and opens UDP and TCP sockets there, on random high ports. Then it installs iptables rules inside that namespace that redirect port fifty-three on one two seven dot zero dot zero dot eleven to those ports. The socket lives in the container's namespace but is owned by the daemon process. That's a nice illustration that sockets belong to namespaces, not to processes. Names of containers on the same network get answered directly. Everything else is forwarded upstream.

### student

Upstream to the host's resolvers?

### teacher

Here's the edge case. On a host running systemd-resolved, etc resolv conf points at one two seven dot zero dot zero dot fifty-three, a stub listener on the host's loopback. That address is meaningless inside the container's namespace. So Docker detects this and reads the real upstream servers from the resolved runtime file instead. On the default bridge, which has no embedded DNS, Docker copies the host's resolv conf, strips loopback nameservers, and if nothing is left, falls back to public resolvers. That's why a laptop on a corporate VPN can resolve internal names on the host but not in a container.

### student

One more network gotcha you hinted at earlier: MTU.

### teacher

Docker zero defaults to fifteen hundred bytes. If the host's real uplink is a VPN or an overlay network with a smaller MTU, large packets from containers need to be fragmented or the sender needs an ICMP "fragmentation needed" message. If some middlebox drops that ICMP, small requests work, and anything large, like a TLS handshake with a long certificate chain, just hangs. It's called a path MTU black hole, and the symptom is curl stalling right after "client hello".

### student

Now cgroups. I know cgroup v2 is a single hierarchy under sys fs cgroup. Where are the sharp edges?

### teacher

Start with structure. In cgroup v2, controllers are enabled per subtree by writing to cgroup subtree control, and there's a "no internal processes" rule: a non-root cgroup that distributes a controller to its children can't hold processes itself. That's why you see leaf cgroups everywhere. And there should be exactly one manager of the tree. If systemd manages cgroups and Docker or kubelet writes to the filesystem directly with the cgroupfs driver, two managers fight. That's why the systemd cgroup driver is the recommended setting.

### student

Memory. What does the limit actually limit?

### teacher

memory max is the hard limit. When usage hits it, the kernel tries direct reclaim inside that cgroup. If reclaim can't free enough, the OOM killer runs, scoped to that cgroup. But what counts toward usage surprises people. It's not just your heap. It includes page cache for files the cgroup has read or written, tmpfs and shared memory pages, and kernel memory: dentries, inodes, socket buffers, page tables. In v2, kernel memory is always accounted. A container that opens a hundred thousand connections or walks a huge directory tree can approach its limit with a tiny heap.

### student

But page cache can be reclaimed, so it shouldn't cause OOM.

### teacher

Clean page cache can be dropped. Dirty pages have to be written back first, which takes time. And tmpfs and shared memory pages can't be dropped at all without swap, because they have no backing file. So writing a temp file to dev shm or a tmpfs mount is memory usage, full stop. Another surprise is the charging rule. A page is charged to the cgroup that first faulted it in. If container A reads a shared library or a big data file first, A pays for it, and container B, which uses the same page, pays nothing. The charge can outlive the process that caused it.

### student

So the docker stats number and memory current don't match.

### teacher

memory current includes all of that cache. Docker stats subtracts inactive file pages to show something closer to the working set. Kubernetes uses its own working set calculation for eviction. To see the truth, read memory stat in the cgroup directory: anon, file, kernel, shmem, sock, and the active and inactive lists. And read memory events, which counts how often the cgroup hit high, max and oom, and how many processes were OOM-killed. A container exiting with code one thirty-seven means SIGKILL, signal nine plus one twenty-eight, and memory events tells you whether the kernel did it.

### student

What's memory high, then?

### teacher

A soft limit. Above memory high, the kernel throttles allocations and reclaims aggressively, but doesn't kill. It slows the workload down instead. Combined with pressure stall information, the memory pressure file, which tells you what fraction of time tasks were stalled waiting on memory, you can catch a container that's thrashing long before it's killed. There's also memory oom group: set it to one and the OOM killer takes out the whole cgroup at once, which is better for a multi-process app than losing one random worker and leaving the rest in a broken state.

### student

And language runtimes? I've seen the JVM and Go both mentioned here.

### teacher

Runtimes size themselves from what they see. Old JVMs read the host's memory and CPU count and picked a heap and thread pool far too big for the container. Since Java ten, also backported to eight update one ninety-one, the JVM reads cgroup limits. Go is a newer story: since Go one point twenty-five, the default GOMAXPROCS respects the cgroup CPU limit. But the Go garbage collector still doesn't read the memory limit by itself. You set GOMEMLIMIT. Node needs its heap flag. Every runtime has its own answer, and the kernel won't tell them anything unless they ask the cgroup files.

### student

CPU limits. I've heard they can make latency worse even when average CPU is low.

### teacher

That's CFS bandwidth throttling, and it's one of the most misunderstood things in containers. A CPU limit is written to cpu max as a quota and a period, by default a period of a hundred milliseconds. A limit of one CPU means a hundred milliseconds of CPU time per hundred-millisecond window, summed across all threads. Now imagine a request that triggers work on eight threads in parallel. They burn the whole quota in about twelve milliseconds. Then every thread in the cgroup is frozen for the remaining eighty-eight. Average utilization looks low, but your p99 latency picks up an eighty-eight millisecond stall. You can see it in cpu stat as nr throttled and throttled usec.

### student

So what do people do?

### teacher

Several things. Use cpu weight, which is proportional sharing, instead of a hard quota when you only need fairness. Make the runtime's thread count match the quota, which is exactly what the Go change addresses. Or use cpu max burst, which lets a cgroup bank unused quota for short spikes. And one more controller worth knowing: pids max. Every task, including every thread, counts. It's your protection against fork bombs, and it's also why a zombie leak from the PID 1 problem eventually turns into "resource temporarily unavailable" on thread creation.

### student

Last section. Storage. I know images are layers and overlayfs stacks them. Take me past the diagram.

### teacher

Overlayfs takes one or more read-only lower directories, one writable upper directory, and a work directory that must be on the same filesystem as the upper. It presents a merged view. Lookups search the upper first, then each lower in order. The work directory exists so that copy-up can be atomic: the file is copied into the work directory, then renamed into place in the upper.

### student

Copy-up happens on write.

### teacher

On any modification, including metadata. Chmod or chown a two gigabyte file from a lower layer, and the entire file is copied up first. There's a metacopy option that copies only metadata, but it isn't the default everywhere. That's why a Dockerfile line that does a recursive chown of a big directory can double your image size: the next layer contains a full copy of every file with only the owner changed.

### student

And deletes are whiteouts.

### teacher

Whiteouts are character device files with device number zero zero, sitting in the upper layer, hiding the lower file. If you delete a whole directory and recreate it, overlayfs marks the new directory opaque with an extended attribute, so the lower directory's contents don't show through. When Docker exports a layer as a tarball, those become special entries in the tar with a dot wh dot prefix. And because layers are immutable, deleting a file in a later layer only adds a whiteout. The bytes are still in the earlier layer and still in the image.

### student

Are there POSIX violations hiding in overlayfs?

### teacher

A few, and they surface in real software. Renaming a directory that comes from a lower layer used to fail with EXDEV, cross-device link, unless the redirect dir feature was on. Well-written tools fall back to copy and delete, but some don't. Hard links between two lower files get broken apart on copy-up unless the index feature is enabled. Inode numbers and device numbers can differ between the lower and upper copy of a file, which confuses tools that use them to detect changes. And on older kernels, if one process had a file open read-only before another process wrote to it and triggered copy-up, the first process kept reading the stale lower copy. The backing filesystem matters too. On XFS it must have been formatted with ftype equals one, or overlay refuses to work correctly.

### student

What about the layer identities? I've noticed two different hashes for the same layer.

### teacher

Because there are two. The digest in the registry manifest is the hash of the compressed tarball, which is what's transferred. The diff ID is the hash of the uncompressed tar, which is what's recorded in the image config. Then there's a chain ID, computed by combining a layer's diff ID with all the layers beneath it, because the same layer on top of a different base is a different filesystem. Recompress the same tar with a different gzip level and the digest changes while the diff ID doesn't. And in recent Docker Engine releases, new installs store images through containerd's snapshotters rather than Docker's original overlay2 graph driver. The mechanics are the same, but the files on disk live somewhere different, which surprises people who go poking around var lib docker.

### student

Volumes bypass all of this?

### teacher

Bind mounts and volumes are mounted on top of the overlay, so writes go straight to the backing filesystem with no copy-up. Two edges. First, a named volume that is empty when first mounted gets pre-populated with whatever the image had at that path. A bind mount never does, it just hides the image's content. That's why mounting a host directory over a path like an app's node modules makes the dependencies vanish. Second, overlay2 has no per-container disk quota unless the backing filesystem is XFS with project quotas, so one container can fill the host disk. The most common way that happens isn't even data. It's the default json file log driver with no max size, writing every line of stdout forever. And remember that a deleted file that's still held open keeps its blocks, so du and df will disagree until the process lets go.

### student

Let me try to stitch this together. A container is a set of tasks whose nsproxy and credentials point somewhere different. PID 1 is special because the kernel drops unhandled signals to it and kills its whole namespace when it dies. Runc has to do namespace work in C before Go starts, and the shim stays behind as the subreaper. Namespaces live as long as anything references them, and proc, meminfo and mount propagation are the leaky parts. Privilege is capability sets, a bounding ceiling, seccomp on syscall numbers but never paths, and user namespaces that give real capabilities over a smaller world, which is exactly why they're attack surface. Networking is veth, bridge, netfilter and conntrack, and published ports go around host firewalls through FORWARD. The embedded DNS is a daemon socket living in my namespace. Memory limits charge page cache, tmpfs and kernel objects to whoever touched them first. CPU limits are a quota per period, so parallel bursts get frozen. And overlayfs copies the whole file on any change, hides deletes with whiteouts, and bends POSIX in a few places.

### teacher

That's the map. The common thread is that none of this is Docker's invention. Each piece is a kernel mechanism with its own rules, and when something breaks, the fastest question is "which mechanism, and which of its rules?" Then go read the kernel's own answer: the files under proc slash PID, the namespace links, memory stat and memory events, cpu stat, and the iptables counters. The kernel is always willing to tell you what it thinks a container is.

### student

Next time something gets OOM-killed, I'm opening memory events before I open the app's dashboard. Thanks, Morgan.

### teacher

Thanks, Riley. See you next time.

## Notes and sources

- Format: two-speaker dialogue, teacher (`teacher` = Morgan) and student (`student` = Riley). These IDs are not yet in `tools/render.py`, so add English voices before rendering, for example `en-US-AndrewMultilingualNeural` and `en-US-AvaMultilingualNeural`. Check the day's Azure voice list.
- Audience: intermediate to advanced Linux users who already know the "namespaces plus cgroups" summary. Commands and paths are spoken in words, not written as code, so the script works when read aloud.
- Length calibration: a reference YouTube narration (`experiments/temp/Recently, I found this book at a local l.md`) ran about 3,800 words in 23.4 minutes once timestamps were stripped, about 160 words per minute. Azure TTS at a slightly reduced rate is likely closer to 145–155 words per minute. Extracted: 104 utterances, 5,764 words (34,104 characters including spaces). That is about 36 minutes at 160 wpm, or about 38 minutes at 150 wpm. Rendered 2026-11-24 with Andrew (teacher) and Ava (student), both at -5% rate with a 400 ms pause between turns: actual length 39:40, about 145 wpm. Six Azure requests, about 40,000 billed characters (estimate).
- Facts to double-check before rendering: the exact number of default Docker capabilities (stated as "around fourteen"); the Ubuntu version that restricted unprivileged user namespaces (23.10); the Go version for cgroup-aware GOMAXPROCS (1.25); the JVM container-support versions (10 and 8u191); whether Docker sets `ip_unprivileged_port_start=0` by default; and which Docker Engine release made the containerd image store the default for new installs (kept vague in the script on purpose).
