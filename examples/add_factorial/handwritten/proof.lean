by_cases hi : 2 ≤ i
· rw [← Nat.add_assoc]
  exact Nat.le_of_lt (add_factorial_succ_lt_factorial_add_succ n hi)
· obtain rfl | rfl : i = 0 ∨ i = 1 := by omega
  · simp
  · rw [show 1 + (n + 1) = n + 1 + 1 by omega, factorial_succ (n + 1)]
    have hpos : 0 < (n + 1)! := factorial_pos _
    have hdouble : 2 * (n + 1)! ≤ (n + 1 + 1) * (n + 1)! := Nat.mul_le_mul_right _ (by omega)
    omega
