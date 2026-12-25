A program `share.py` contains the function `share(total, parts)`. It shares `total` cents, an integer >= 0, among people. `parts` is a list of tuples `(name, weight, cap)`: the weight is an integer >= 0, and the cap is the most cents the person takes, or None for no cap. The result is a dict from name to cents, in the order of `parts`.

1. In each round, the cents that are left are shared among the open people in proportion to their weights. At the start, everybody with a weight above 0 is open. People with weight 0 always get 0.
2. If the exact share of one or more open people, as a fraction and not rounded, is greater than their cap, all of them get exactly their cap and are closed, their cents are taken off, and a new round starts with the rest of the people.
3. Otherwise the shares are rounded down, and the cents that are still missing go one each to the open people with the largest remainders. With equal remainders, the person with the smaller weight comes first, then the one who comes first in `parts`.
4. If cents cannot be given to anybody because all caps are reached or nobody has a weight above 0, the function raises ValueError. A total of 0 gives 0 to everybody and never raises this error.
5. ValueError if a name occurs twice, or if the total, a weight or a cap is negative.
