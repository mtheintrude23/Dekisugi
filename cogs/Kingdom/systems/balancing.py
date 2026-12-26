def building_cost(base,level):
    return {k:int(v*max(1,level)) for k,v in base.items()}
def clamp_stat(value,low=0,high=100): return max(low,min(high,int(value)))
