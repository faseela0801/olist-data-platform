# Official Airflow image plus the extra packages our ETL code imports.
FROM apache/airflow:3.2.0

COPY requirements-airflow.txt /tmp/requirements-airflow.txt

# Pinning apache-airflow to the image's own version stops pip from
# upgrading or downgrading Airflow while installing our packages.
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/requirements-airflow.txt