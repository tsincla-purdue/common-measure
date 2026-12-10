-- Common Measure fixture. An affine combination only.
-- No transform identity or verification claim is supplied.
def affineChord (a b q : Rat) : Rat := (1 - q) * a + q * b
