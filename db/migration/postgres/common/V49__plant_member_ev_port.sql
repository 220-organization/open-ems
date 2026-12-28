-- Allow 220-km.com EV charging ports as plant members.

ALTER TABLE plant_member DROP CONSTRAINT IF EXISTS ck_plant_member_provider;
ALTER TABLE plant_member ADD CONSTRAINT ck_plant_member_provider CHECK (
    provider IN ('deye', 'huawei', 'ubetter', 'gridlab', 'ev')
);
