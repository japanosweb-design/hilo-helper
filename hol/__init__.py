"""Ajudante local para o modo Higher or Lower do MADFUT 27."""
import os

# Antes do primeiro "import numpy": com um thread por núcleo o BLAS gasta mais tempo
# coordenando do que calculando nas matrizes pequenas usadas aqui.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
