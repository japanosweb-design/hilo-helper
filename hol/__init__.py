"""HiLo Helper: ajudante local para o modo Higher or Lower do MADFUT 27 (não oficial)."""
import os

VERSAO = "1.0.1"                     # a tag da versão tem que ser "v" + este número

# Antes do primeiro "import numpy": com um thread por núcleo o BLAS gasta mais tempo
# coordenando do que calculando nas matrizes pequenas usadas aqui.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
