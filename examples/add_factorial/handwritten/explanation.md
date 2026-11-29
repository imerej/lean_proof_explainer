1. **Statement.** For all natural numbers $i$ and $n$, $i + (n+1)! \le (i + n + 1)!$: adding $i$ to a
factorial is never more than moving the factorial's argument up by $i$.

2. **Idea.** For $i \ge 2$ this is a weak form of a strict inequality proved just before this theorem in
the same file, $i + (n+1)! < (i+n+1)!$ for $i \ge 2$. That strict version is false for $i = 0$
(both sides equal $(n+1)!$) and for $i = 1$ when $n = 0$ ($1 + 1! = 2 = 2!$), which is why the theorem is
stated with $\le$ and why the two small values of $i$ are handled by hand.

3. **Proof outline.**
   1. Split into $i \ge 2$ and $i < 2$.
   2. If $i \ge 2$: rewrite $i + (n+1)$ as $(i+n)+1$ and apply the strict inequality above; a strict
      inequality implies the weak one.
   3. If $i < 2$, then $i = 0$ or $i = 1$.
      - $i = 0$: both sides are $(n+1)!$.
      - $i = 1$: the right side is $(n+2)! = (n+2)\,(n+1)!$. Since $n + 2 \ge 2$, this is at least
        $2\,(n+1)! = (n+1)! + (n+1)!$, and the second copy of $(n+1)!$ is at least $1$ because a
        factorial is positive. So $(n+2)! \ge (n+1)! + 1$, which is the claim.

4. **Where the difficulty is.** Only the case $i = 1$ needs an argument: it reduces to $1 \le (n+1)\,(n+1)!$,
i.e. to positivity of a product, once $(n+2)!$ is unfolded one step.
