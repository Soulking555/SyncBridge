// Runs once, when the data volume is empty. Gives each service its own user and database.
for (const name of ["customers", "orders"]) {
  const database = `${name}_db`;
  db.getSiblingDB(database).createUser({
    user: `${name}_user`,
    pwd: process.env[`${name.toUpperCase()}_DB_PASSWORD`],
    roles: [{ role: "readWrite", db: database }],
  });
}
