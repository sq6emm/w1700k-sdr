"""eht_sel: the model under test. MODEL=orig -> ../ehtmodel/eht_tx.py, else model/eht_tx_fixed.py."""
import os, sys
_here = os.path.dirname(os.path.abspath(__file__))
if os.environ.get('MODEL', 'fixed') == 'orig':
    sys.path.insert(0, os.path.join(_here, '..', 'ehtmodel'))
    from eht_tx import *          # noqa
    import eht_tx as _m
else:
    sys.path.insert(0, os.path.join(_here, 'model'))
    from eht_tx_fixed import *    # noqa
    import eht_tx_fixed as _m
_ks_index = _m._ks_index
