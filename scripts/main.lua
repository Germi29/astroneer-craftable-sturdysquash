-- Craftable Sturdysquash (UE4SS helper for existing & new saves)
-- Ensures Pumpkin_Seed_Offspring_01_IT has valid Backpack CatalogData (cost 0),
-- unlocks it on AstroGameState for existing saves, and refreshes Backpack Printers.

local MOD_TAG = "[CraftableSturdysquash] "
local SEED_IT_CLASS_PATH = "/Game/Scenarios/Limited/Pumpkins/Pumpkin_Seed_Offspring_01_IT.Pumpkin_Seed_Offspring_01_IT_C"
local SEED_IT_CDO_PATH   = "/Game/Scenarios/Limited/Pumpkins/Pumpkin_Seed_Offspring_01_IT.Default__Pumpkin_Seed_Offspring_01_IT_C"
local BACKPACK_CAT_PATH  = "/Game/Items/ItemTypes/CatalogCategories/ItemCategory_Backpack.ItemCategory_Backpack"
local SEED_MESH_PATH     = "/Game/Models/Discoveries/Seeds/seed_060_round_pumpkin_grown_a.seed_060_round_pumpkin_grown_a"
local CATALOG_DATA_CLASS = "/Script/Astro.ItemCatalogData"

local function Log(msg)
    print(MOD_TAG .. tostring(msg) .. "\n")
end

local function IsValidObj(obj)
    return obj ~= nil and obj:IsValid()
end

local function EnsureCatalogData()
    local seedCDO = StaticFindObject(SEED_IT_CDO_PATH)
    if not IsValidObj(seedCDO) then
        Log("Seed CDO not loaded yet: " .. SEED_IT_CDO_PATH)
        return false
    end

    local ok, existing = pcall(function() return seedCDO.CatalogData end)
    if ok and IsValidObj(existing) then
        pcall(function() existing.UnlockCost = 0 end)
        return true
    end

    local catClass = StaticFindObject(CATALOG_DATA_CLASS)
    if not IsValidObj(catClass) then
        Log("Could not find /Script/Astro.ItemCatalogData")
        return false
    end

    local catData = StaticConstructObject(catClass, seedCDO)
    if not IsValidObj(catData) then
        Log("StaticConstructObject(ItemCatalogData) failed")
        return false
    end

    pcall(function()
        catData.UnlockCost = 0
        catData.bIsBaseItem = true
        catData.CategorySequenceNumber = 99
    end)

    local backpackCat = StaticFindObject(BACKPACK_CAT_PATH)
    if IsValidObj(backpackCat) then
        pcall(function() catData.Category = backpackCat end)
    end

    local seedMesh = StaticFindObject(SEED_MESH_PATH)
    if IsValidObj(seedMesh) then
        pcall(function() catData.CatalogMesh = seedMesh end)
    end

    local setOk, setErr = pcall(function() seedCDO.CatalogData = catData end)
    if not setOk then
        Log("Failed assigning CatalogData: " .. tostring(setErr))
        return false
    end

    Log("Constructed and assigned ItemCatalogData (UnlockCost=0, Backpack category) to Sturdysquash Seed CDO")
    return true
end

local function IsSeedUnlocked(gameState, seedClass)
    local ok, res = pcall(function()
        return gameState:IsItemTypeUnlocked(seedClass)
    end)
    if ok and type(res) == "boolean" then
        return res
    end

    local found = false
    pcall(function()
        local arr = gameState.UnlockedItemTypes
        if arr ~= nil then
            arr:ForEach(function(_, elem)
                local val = elem:get()
                if IsValidObj(val) and val:GetAddress() == seedClass:GetAddress() then
                    found = true
                end
            end)
        end
    end)
    return found
end

local function RefreshAllPrinters()
    local printers = FindAllOf("PrinterComponent")
    if printers == nil then
        return 0
    end
    local count = 0
    for _, printer in ipairs(printers) do
        if IsValidObj(printer) then
            pcall(function() printer:InitializeBlueprintRows() end)
            pcall(function() printer:OnAuthorityUnlockedItemsChanged() end)
            count = count + 1
        end
    end
    return count
end

local function ApplySturdysquashUnlock(passName)
    local gameState = FindFirstOf("AstroGameState")
    if not IsValidObj(gameState) then
        return
    end

    local seedClass = StaticFindObject(SEED_IT_CLASS_PATH)
    if not IsValidObj(seedClass) then
        Log(passName .. ": Seed ItemType class not loaded yet")
        return
    end

    local catOk = EnsureCatalogData()
    local unlockedBefore = IsSeedUnlocked(gameState, seedClass)

    if not unlockedBefore then
        local pc = FindFirstOf("PlayController")
        if IsValidObj(pc) then
            local ok, err = pcall(function()
                pc:ServerRequestUnlockItem(seedClass)
            end)
            if ok then
                Log(passName .. ": Called PlayController:ServerRequestUnlockItem(Sturdysquash Seed)")
            else
                Log(passName .. ": ServerRequestUnlockItem error: " .. tostring(err))
            end
        else
            Log(passName .. ": PlayController not found")
        end

        pcall(function() gameState:BroadcastUnlockedItemsChanged() end)
    end

    local unlockedAfter = IsSeedUnlocked(gameState, seedClass)
    local refreshed = RefreshAllPrinters()
    Log(string.format(
        "%s: CatalogData=%s | UnlockedBefore=%s | UnlockedAfter=%s | RefreshedPrinters=%d",
        passName,
        tostring(catOk),
        tostring(unlockedBefore),
        tostring(unlockedAfter),
        refreshed
    ))
end

local function ScheduleUnlock()
    ExecuteWithDelay(2000, function()
        ExecuteInGameThread(function()
            pcall(ApplySturdysquashUnlock, "Pass1")
        end)
    end)
    ExecuteWithDelay(5500, function()
        ExecuteInGameThread(function()
            pcall(ApplySturdysquashUnlock, "Pass2")
        end)
    end)
end

RegisterHook("/Script/Engine.PlayerController:ClientRestart", function(self, NewPawn)
    ScheduleUnlock()
end)

Log("Loaded CraftableSturdysquash UE4SS helper")
