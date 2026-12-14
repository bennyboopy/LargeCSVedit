"""Explicit, dimension-checked unit conversion; no automatic inference."""
from decimal import Decimal
from measurement_alignment import decimal_value

# value in base unit = value*scale + offset. Decimal constants avoid binary
# rounding; rad/s conversion uses 28-digit pi, torque factors exact SI definitions.
D=Decimal; PI=D('3.141592653589793238462643383')
UNITS={
 'Torque':{'Nm':(D(1),D(0)),'lb-ft':(D('1.3558179483314004'),D(0)),'lb-in':(D('0.1129848290276167'),D(0))},
 'Rotation speed':{'rpm':(D(1),D(0)),'rad/s':(D(60)/(2*PI),D(0)),'rev/s':(D(60),D(0))},
 'Force':{'N':(D(1),D(0)),'kN':(D(1000),D(0)),'lbf':(D('4.4482216152605'),D(0))},
 'Pressure':{'Pa':(D(1),D(0)),'kPa':(D(1000),D(0)),'bar':(D(100000),D(0)),'psi':(D('6894.757293168361'),D(0))},
 'Speed':{'m/s':(D(1),D(0)),'km/h':(D(1)/D('3.6'),D(0)),'mph':(D('0.44704'),D(0))},
 'Length':{'m':(D(1),D(0)),'mm':(D('.001'),D(0)),'in':(D('.0254'),D(0))},
 'Time':{'s':(D(1),D(0)),'ms':(D('.001'),D(0)),'us':(D('.000001'),D(0))},
 'Temperature':{'K':(D(1),D(0)),'degC':(D(1),D('273.15')),'degF':(D(5)/D(9),D('273.15')-D(32)*D(5)/D(9))},
 'Power':{'W':(D(1),D(0)),'kW':(D(1000),D(0)),'hp (mechanical)':(D('745.69987158227022'),D(0))},
 'Acceleration':{'m/s^2':(D(1),D(0)),'g':(D('9.80665'),D(0))},
}


def convert(value,kind,source,target):
    if value is None or value=='':return ''
    a,b=UNITS[kind][source]; c,d=UNITS[kind][target]
    return str((decimal_value(value,'measurement')*a+b-d)/c)
