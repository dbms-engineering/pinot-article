# Peak-season analytics demo

PostgreSQL → Debezium → Kafka → Apache Pinot 1.6.1. All data is synthetic. Not for production.

Run from this directory. You need Docker with 8 GB of memory and Python 3.

```sh
./setup.sh                  # start everything and load 1,000,000 orders
python3 bench/run.py        # checkout throughput with the dashboard on each database
python3 bench/freshness.py  # delay from commit to visible in Pinot
docker compose down -v      # remove the stack and its data
```

`bench/run.py` deletes the orders that it created before each scenario. Those deletes do not reach Pinot. Run `docker compose down -v` and `./setup.sh` again for a clean state.

The article compares four designs with `bench/evaluate.py`. Its docstring gives the commands, and the records go to `../results/`.
