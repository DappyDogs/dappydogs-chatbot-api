import { readFileSync } from "node:fs";
import { after, afterEach, before, describe, test } from "node:test";

import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
} from "@firebase/rules-unit-testing";
import {
  collection,
  doc,
  getDoc,
  getDocs,
  setDoc,
} from "firebase/firestore";

const projectId = "demo-dappydogs";
let environment;

before(async () => {
  environment = await initializeTestEnvironment({
    projectId,
    firestore: {
      rules: readFileSync("firebase/firestore.health-records.rules", "utf8"),
    },
  });
});

afterEach(async () => {
  await environment.clearFirestore();
});

after(async () => {
  await environment.cleanup();
});

async function seedRecord(uid = "owner-user", recordId = "health_01") {
  await environment.withSecurityRulesDisabled(async (context) => {
    await setDoc(doc(context.firestore(), "Users", uid, "healthRecords", recordId), {
      ownerUid: uid,
      recordId,
      recordType: "vaccination",
      schemaVersion: 2,
      petId: "dappy",
    });
  });
}

describe("reglas de healthRecords", () => {
  test("el propietario autenticado puede leer su registro", async () => {
    await seedRecord();
    const database = environment.authenticatedContext("owner-user").firestore();

    await assertSucceeds(
      getDoc(doc(database, "Users", "owner-user", "healthRecords", "health_01")),
    );
  });

  test("el propietario autenticado puede listar exclusivamente su subcolección", async () => {
    await seedRecord();
    const database = environment.authenticatedContext("owner-user").firestore();

    await assertSucceeds(
      getDocs(collection(database, "Users", "owner-user", "healthRecords")),
    );
  });

  test("otro usuario no puede leer ni confirmar la existencia del registro", async () => {
    await seedRecord();
    const database = environment.authenticatedContext("other-user").firestore();

    await assertFails(
      getDoc(doc(database, "Users", "owner-user", "healthRecords", "health_01")),
    );
  });

  test("un usuario no autenticado no puede leer registros", async () => {
    await seedRecord();
    const database = environment.unauthenticatedContext().firestore();

    await assertFails(
      getDoc(doc(database, "Users", "owner-user", "healthRecords", "health_01")),
    );
  });

  test("ningún cliente puede crear o modificar registros directamente", async () => {
    await seedRecord();
    const database = environment.authenticatedContext("owner-user").firestore();

    await assertFails(
      setDoc(doc(database, "Users", "owner-user", "healthRecords", "health_02"), {
        ownerUid: "owner-user",
        recordId: "health_02",
        recordType: "vaccination",
        schemaVersion: 2,
        petId: "dappy",
      }),
    );
    await assertFails(
      setDoc(doc(database, "Users", "owner-user", "healthRecords", "health_01"), {
        recordType: "medication",
      }),
    );
  });
});
