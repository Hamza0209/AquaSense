import pickle, sys
sys.path.insert(0, '../anfis')
from pretrain_anfis import ANFISGaussianModel

m = pickle.load(open('../anfis/models/anfis_Cobia.pkl', 'rb'))
test = {
    'temperature': 28.5,
    'salinity': 33.0,
    'dissolved_oxygen': 6.0,
    'ph': 8.04,
    'current_speed': 0.15
}
print('Score:', m.predict_single(test))
print('Features:', m.feature_list)
print('Params:', m.params)