from collections import deque
def shortest_path(start,goal,blocked=()):
    blocked=set(blocked); queue=deque([(start,[start])]); seen={start}
    while queue:
        pos,path=queue.popleft()
        if pos==goal:return path
        for nxt in ((pos[0]+1,pos[1]),(pos[0]-1,pos[1]),(pos[0],pos[1]+1),(pos[0],pos[1]-1)):
            if nxt not in blocked and nxt not in seen:
                seen.add(nxt);queue.append((nxt,path+[nxt]))
    return []
